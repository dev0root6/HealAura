"""Sign in with Google, and the optional Calendar and Drive connection.

Both start with POST /auth/google/start, which returns Google's consent address,
and come back through GET /auth/google/callback. A cookie ties the trip to the
browser that began it, so nobody can finish someone else's. The session token is
never put in an address: the app gets a one-time code and swaps it at /finish.
"""

import hashlib
import json
import logging
import re
import secrets
from datetime import time
from typing import Literal, Optional

import asyncpg
from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

import auth
import backups
import db
import google_client
from models import LoginResponse, UserOut
from routes.auth import _start_session

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/google", tags=["google"])

COOKIE = "healaura_google"
FLOW_SECONDS = 600
FINISH_SECONDS = 120


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class StartIn(BaseModel):
    purpose: Literal["login", "calendar", "calendar_read", "drive"]


class FinishIn(BaseModel):
    code: str = Field(min_length=10, max_length=200)


class BackupIn(BaseModel):
    every: Optional[Literal["daily", "weekly", "monthly"]] = None  # none turns it off


class RoutineIn(BaseModel):
    kind: Literal["checkin", "breathe", "winddown"]
    at: Optional[time] = None  # none removes the slot
    weekdays_only: bool = False


@router.get("/status")
async def status() -> dict:
    """Whether to show Google buttons at all."""
    return {"enabled": google_client.configured()}


@router.post("/start")
async def start(payload: StartIn, response: Response, authorization: str = Header(default="")) -> dict:
    if not google_client.configured():
        raise HTTPException(status_code=503, detail="Google isn't set up on this server yet.")
    user_id = email = None
    scopes = list(google_client.IDENTITY_SCOPES)
    offline = payload.purpose != "login"
    if offline:
        user = await auth.get_current_user(authorization)
        user_id, email = user.id, user.email
        connection = await db.get_google_connection(user.id)
        if connection:
            email = connection["google_email"]
            if connection["refresh_token"]:  # keep what they already allowed
                scopes += [s for s in google_client.FEATURE_SCOPES.values() if s in connection["scopes"]]
        wanted = google_client.FEATURE_SCOPES[payload.purpose]
        if wanted not in scopes:
            scopes.append(wanted)
    state, verifier, browser = (secrets.token_urlsafe(48) for _ in range(3))
    await db.start_google_flow(_hash(state), _hash(browser), payload.purpose, user_id, verifier)
    response.set_cookie(
        COOKIE, browser, max_age=FLOW_SECONDS, path="/auth/google", httponly=True, samesite="lax",
        secure=google_client.APP_URL.startswith("https://"),
    )
    return {"url": google_client.consent_url(state, verifier, scopes, offline=offline, email=email)}


def _back(result: str) -> RedirectResponse:
    # After "#", so it never reaches a server or its logs.
    return RedirectResponse(f"{google_client.APP_URL}/#google-{result}", status_code=303)


@router.get("/callback", include_in_schema=False)
async def callback(
    state: str = "", code: str = "", error: str = "", healaura_google: str = Cookie(default="")
) -> RedirectResponse:
    flow = await db.take_google_flow(_hash(state), _hash(healaura_google), FLOW_SECONDS)
    if not flow or flow["purpose"] == "session":
        return _back("error=expired")
    if error or not code:
        return _back("error=cancelled")
    try:
        tokens, claims = await google_client.exchange_code(code, flow["code_verifier"])
    except google_client.GoogleError as exc:
        logger.warning("Google sign-in failed: %s", exc)
        return _back("error=failed")

    if flow["purpose"] == "login":
        user_id, problem = await _account_for(claims)
        if problem:
            return _back(f"error={problem}")
        ticket = secrets.token_urlsafe(32)
        await db.start_google_flow(_hash(ticket), _hash(healaura_google), "session", user_id, None)
        return _back(f"signin={ticket}")

    # People can untick a permission on Google's page.
    granted = tokens.get("scope", "").split()
    if google_client.FEATURE_SCOPES[flow["purpose"]] not in granted or not tokens.get("refresh_token"):
        return _back("error=notallowed")
    await db.save_google_connection(
        flow["user_id"], claims["sub"], claims.get("email", ""),
        google_client.encrypt(tokens["refresh_token"]),
        [s for s in google_client.FEATURE_SCOPES.values() if s in granted],
    )
    google_client.forget(flow["user_id"])
    return _back(f"connected={flow['purpose']}")


async def _account_for(claims: dict) -> tuple[Optional[object], Optional[str]]:
    """The HealAura account for a Google identity, making or linking one. Returns (user id, problem)."""
    linked = await db.user_id_for_google(claims["sub"])
    if linked:
        return linked, None
    email = (claims.get("email") or "").strip().lower()
    if not email or claims.get("email_verified") is not True:
        return None, "unverified"
    existing = await db.fetch_user_auth(email)
    if existing:
        # Google vouches for the current owner only of Gmail and Workspace addresses.
        if not (email.endswith("@gmail.com") or claims.get("hd")):
            return None, "usepassword"
        await db.link_google(claims["sub"], existing["id"])
        return existing["id"], None

    name = " ".join((claims.get("given_name") or claims.get("name") or "").split())[:40] or None
    base = re.sub(r"[^a-z0-9_.-]", "", email.split("@")[0])[:24].strip(".-") or "friend"
    if len(base) < 3:
        base = f"{base}-user"
    # No one knows this password; "Forgot password" sets a real one if they ever want it.
    password_hash = auth.hash_password(secrets.token_urlsafe(32))
    for attempt in range(6):
        username = base if attempt == 0 else f"{base}{secrets.randbelow(9000) + 1000}"
        if await db.username_taken(username):
            continue
        try:
            return await db.create_google_user(username, password_hash, email, name, claims["sub"]), None
        except asyncpg.UniqueViolationError:
            # Two tabs at once, or the name was just taken.
            linked = await db.user_id_for_google(claims["sub"])
            if linked:
                return linked, None
    return None, "failed"


@router.post("/finish", response_model=LoginResponse)
async def finish(payload: FinishIn, response: Response, healaura_google: str = Cookie(default="")) -> LoginResponse:
    """Swap the one-time code for a session."""
    flow = await db.take_google_flow(_hash(payload.code), _hash(healaura_google), FINISH_SECONDS)
    record = await db.fetch_user(flow["user_id"]) if flow and flow["purpose"] == "session" else None
    if not record:
        raise HTTPException(status_code=400, detail="That Google sign-in has expired. Please try again.")
    response.delete_cookie(COOKIE, path="/auth/google")
    return await _start_session(record)


# --- the optional connection ---

@router.get("/connection")
async def connection(user: UserOut = Depends(auth.get_current_user)) -> dict:
    enabled = google_client.configured()
    found = await db.get_google_connection(user.id) if enabled else None
    return {
        "enabled": enabled,
        "email": found["google_email"] if found else None,
        "needs_reconnect": bool(found and not found["refresh_token"]),
        **{feature: google_client.has(found, feature) for feature in google_client.FEATURE_SCOPES},
        "routines": json.loads(found["routines"]) if found else {},
        "backup": {
            "every": found["backup_every"] if found else None,
            "last_at": found["backup_last_at"] if found else None,
            "problem": found["backup_problem"] if found else None,
        },
    }


@router.delete("/connection")
async def disconnect(user: UserOut = Depends(auth.get_current_user)) -> dict:
    """Give up all access. What's already in their Calendar and Drive stays theirs."""
    found = await db.get_google_connection(user.id)
    if found:
        await google_client.revoke(found)
        await db.delete_google_connection(user.id)
        google_client.forget(user.id)
    return {"status": "ok"}


def _problem(exc: google_client.GoogleError) -> HTTPException:
    if isinstance(exc, google_client.NotConnected):
        return HTTPException(status_code=409, detail="Google isn't connected, or the access has expired. Connect it in Profile.")
    logger.warning("Google request failed: %s", exc)
    return HTTPException(status_code=502, detail="Google didn't respond properly. Please try again.")


@router.put("/routines")
async def routines(payload: RoutineIn, user: UserOut = Depends(auth.get_current_user)) -> dict:
    """Add, change or remove a repeating self-care slot in their HealAura calendar."""
    try:
        return await google_client.set_routine(user.id, payload.kind, payload.at, payload.weekdays_only)
    except google_client.GoogleError as exc:
        raise _problem(exc) from exc


@router.post("/diary")
async def export_diary(user: UserOut = Depends(auth.get_current_user)) -> dict:
    """Copy every diary page into one Google Doc in their own Drive."""
    try:
        url, pages = await backups.back_up(user)
    except google_client.GoogleError as exc:
        raise _problem(exc) from exc
    if not url:
        raise HTTPException(status_code=400, detail="There are no diary pages to save yet.")
    return {"url": url, "pages": pages}


@router.put("/backup")
async def set_backup(payload: BackupIn, user: UserOut = Depends(auth.get_current_user)) -> dict:
    """Turn automatic diary backup on or off. The first one runs at the next scheduled check."""
    if payload.every and not google_client.has(await db.get_google_connection(user.id), "drive"):
        raise _problem(google_client.NotConnected("Drive isn't connected"))
    await db.update_google_connection(user.id, "backup_every", payload.every)
    return {"every": payload.every}
