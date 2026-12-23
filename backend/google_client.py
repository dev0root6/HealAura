"""Google: sign-in, and optional Calendar and Drive access.

Sign-in asks only for name and email. Calendar and Drive are separate, optional
permissions, each the narrowest Google offers for the job:
  - calendar:       a "HealAura" calendar this app makes; no access to other calendars
  - calendar_read:  read events, so HealAura knows what the week looks like
  - drive:          only files this app creates

Setup: GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET from a "Web application" OAuth
client whose redirect addresses include <APP_URL>/auth/google/callback.
"""

import base64
import hashlib
import json
import logging
import os
import secrets
import time as _time
from datetime import date, datetime, time, timedelta
from html import escape
from typing import Optional
from urllib.parse import quote, urlencode
from uuid import UUID

import httpx
from cryptography.fernet import Fernet, InvalidToken
from dotenv import load_dotenv

import db
import runtime
from models import EntryOut

load_dotenv()

logger = logging.getLogger(__name__)

CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
_PRODUCTION_HOST = os.getenv("VERCEL_PROJECT_PRODUCTION_URL", "")
APP_URL = (
    os.getenv("APP_URL")
    or (f"https://{_PRODUCTION_HOST}" if runtime.ON_VERCEL and _PRODUCTION_HOST else "http://localhost:5173")
).rstrip("/")
REDIRECT_URI = f"{APP_URL}/auth/google/callback"
TIMEZONE = os.getenv("REMINDER_TIMEZONE", "Asia/Kolkata")

# Overridable so tests can point at a stand-in.
AUTH_URL = os.getenv("GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth")
OAUTH_URL = os.getenv("GOOGLE_OAUTH_URL", "https://oauth2.googleapis.com")
API_URL = os.getenv("GOOGLE_API_URL", "https://www.googleapis.com")

IDENTITY_SCOPES = ["openid", "email", "profile"]
FEATURE_SCOPES = {
    "calendar": "https://www.googleapis.com/auth/calendar.app.created",
    "calendar_read": "https://www.googleapis.com/auth/calendar.events.readonly",
    "drive": "https://www.googleapis.com/auth/drive.file",
}

_client: Optional[httpx.AsyncClient] = None
_access: dict[UUID, tuple[str, str, float]] = {}  # user: (stored refresh token, access token, good until)
_upcoming: dict[UUID, tuple[float, list[dict]]] = {}


class GoogleError(RuntimeError):
    """Google refused or couldn't be reached."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class NotConnected(GoogleError):
    """This permission was never given, was taken back, or has expired."""


def configured() -> bool:
    return bool(CLIENT_ID and CLIENT_SECRET)


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=15.0)
    return _client


async def close_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


# --- consent and tokens ---

def _cipher() -> Fernet:
    # Derived from the client secret: changing it means everyone reconnects.
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"healaura-google:" + CLIENT_SECRET.encode()).digest()))


def encrypt(token: str) -> str:
    return _cipher().encrypt(token.encode()).decode()


def consent_url(state: str, code_verifier: str, scopes: list[str], *, offline: bool, email: Optional[str]) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest()).rstrip(b"=").decode()
    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": " ".join(scopes),
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "consent" if offline else "select_account",
    }
    if offline:
        params["access_type"] = "offline"
    if email:
        params["login_hint"] = email
    return f"{AUTH_URL}?{urlencode(params)}"


async def _token_request(data: dict) -> dict:
    try:
        resp = await _get_client().post(
            f"{OAUTH_URL}/token", data={**data, "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
        )
    except httpx.HTTPError as exc:
        raise GoogleError(f"Google sign-in service unreachable: {exc!r}") from exc
    if resp.status_code != 200:
        try:
            reason = resp.json().get("error", "")
        except ValueError:
            reason = ""
        error = NotConnected if reason == "invalid_grant" else GoogleError
        raise error(f"Google token error {resp.status_code}: {reason}", resp.status_code)
    return resp.json()


async def exchange_code(code: str, code_verifier: str) -> tuple[dict, dict]:
    """Trade the code for tokens. Returns (tokens, who signed in)."""
    tokens = await _token_request(
        {"grant_type": "authorization_code", "code": code, "code_verifier": code_verifier, "redirect_uri": REDIRECT_URI}
    )
    # The ID token came straight from Google over TLS, so its claims can be read
    # without checking the signature (OpenID Connect Core 3.1.3.7).
    try:
        payload = tokens["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (KeyError, IndexError, ValueError) as exc:
        raise GoogleError("Google didn't say who signed in") from exc
    if (
        claims.get("aud") != CLIENT_ID
        or claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com")
        or claims.get("exp", 0) < _time.time() - 60
        or not claims.get("sub")
    ):
        raise GoogleError("Google's answer wasn't meant for this app")
    return tokens, claims


async def revoke(connection: dict) -> None:
    """Best effort: take back the access at Google's side too."""
    try:
        token = _cipher().decrypt(connection["refresh_token"].encode()).decode()
        await _get_client().post(f"{OAUTH_URL}/revoke", data={"token": token})
    except (AttributeError, InvalidToken, httpx.HTTPError) as exc:
        logger.info("Could not revoke Google access: %r", exc)


def has(connection: Optional[dict], feature: str) -> bool:
    return bool(connection and connection["refresh_token"] and FEATURE_SCOPES[feature] in connection["scopes"])


async def _connection(user_id: UUID, feature: str) -> dict:
    connection = await db.get_google_connection(user_id) if configured() else None
    if not has(connection, feature):
        raise NotConnected("Google isn't connected for this")
    return connection


async def _access_token(connection: dict) -> str:
    user_id, stored = connection["user_id"], connection["refresh_token"]
    cached = _access.get(user_id)
    if cached and cached[0] == stored and cached[2] > _time.monotonic():
        return cached[1]
    try:
        refresh_token = _cipher().decrypt(stored.encode()).decode()
        tokens = await _token_request({"grant_type": "refresh_token", "refresh_token": refresh_token})
    except (InvalidToken, NotConnected) as exc:
        # Revoked, or expired after 7 days while the Google project is in "Testing".
        await db.update_google_connection(user_id, "refresh_token", None)
        raise NotConnected("Google access has expired. Please reconnect.") from exc
    _access[user_id] = (stored, tokens["access_token"], _time.monotonic() + tokens.get("expires_in", 3600) - 120)
    return tokens["access_token"]


async def _call(connection: dict, method: str, path: str, **kwargs) -> dict:
    token = await _access_token(connection)
    headers = {"Authorization": f"Bearer {token}", **kwargs.pop("headers", {})}
    try:
        resp = await _get_client().request(method, f"{API_URL}{path}", headers=headers, **kwargs)
    except httpx.HTTPError as exc:
        raise GoogleError(f"Google unreachable: {exc!r}") from exc
    if resp.status_code == 401:
        _access.pop(connection["user_id"], None)
    if resp.status_code >= 400:
        raise GoogleError(f"Google error {resp.status_code}: {resp.text[:300]}", resp.status_code)
    return resp.json() if resp.content else {}


# --- the HealAura calendar ---

async def _calendar_id(connection: dict) -> str:
    if connection["calendar_id"]:
        return connection["calendar_id"]
    made = await _call(
        connection, "POST", "/calendar/v3/calendars", json={"summary": "HealAura", "timeZone": TIMEZONE}
    )
    await db.update_google_connection(connection["user_id"], "calendar_id", made["id"])
    connection["calendar_id"] = made["id"]
    return made["id"]


async def _put_event(connection: dict, event_id: str, body: dict) -> dict:
    """Create or replace an event under our own id, so a retry can't add it twice."""
    for attempt in range(2):
        base = f"/calendar/v3/calendars/{quote(await _calendar_id(connection), safe='')}/events"
        try:
            return await _call(connection, "POST", base, json={**body, "id": event_id})
        except GoogleError as exc:
            if exc.status == 409:  # already there, or deleted earlier: overwrite and bring back
                return await _call(connection, "PUT", f"{base}/{event_id}", json={**body, "status": "confirmed"})
            if exc.status in (404, 410) and attempt == 0:  # they deleted the calendar; make a new one
                connection["calendar_id"] = None
                continue
            raise
    raise GoogleError("Could not write to the calendar")


async def _delete_event(connection: dict, event_id: str) -> None:
    if not connection["calendar_id"]:
        return
    path = f"/calendar/v3/calendars/{quote(connection['calendar_id'], safe='')}/events/{event_id}"
    try:
        await _call(connection, "DELETE", path)
    except GoogleError as exc:
        if exc.status not in (404, 410):  # already gone is fine
            raise


def event_body(title: str, day: date, at: Optional[time]) -> dict:
    """Only the short title, never journal text: calendars get shared and seen on lock screens."""
    body = {"summary": title, "visibility": "private"}
    if at:
        start = datetime.combine(day, at)
        body["start"] = {"dateTime": start.isoformat(), "timeZone": TIMEZONE}
        body["end"] = {"dateTime": (start + timedelta(hours=1)).isoformat(), "timeZone": TIMEZONE}
        minutes = 60
    else:
        body["start"] = {"date": day.isoformat()}
        body["end"] = {"date": (day + timedelta(days=1)).isoformat()}
        minutes = 180  # 9 PM the evening before
    body["reminders"] = {"useDefault": False, "overrides": [{"method": "popup", "minutes": minutes}]}
    return body


async def sync_event(user_id: UUID, entry: EntryOut) -> str:
    """Put a reminder in the calendar: "added", "off" (not connected) or "failed"."""
    try:
        connection = await _connection(user_id, "calendar")
        event = await _put_event(
            connection, entry.id.hex, event_body(entry.event_title, entry.event_date, entry.event_time)
        )
    except NotConnected:
        await db.set_calendar_synced(entry.id, False)
        return "off"
    except GoogleError as exc:
        logger.warning("Calendar sync failed: %s", exc)
        await db.set_calendar_synced(entry.id, False)
        return "failed"
    link = event.get("htmlLink") or ""
    await db.set_calendar_synced(entry.id, True, link if link.startswith("https://") else None)
    return "added"


async def remove_event(user_id: UUID, entry_id: UUID) -> None:
    await _delete_event(await _connection(user_id, "calendar"), entry_id.hex)


# --- repeating self-care slots ---

# Event ids may only use the letters a to v.
ROUTINES = {
    "checkin": ("HealAura check-in", "ra"),
    "breathe": ("Short break", "rb"),
    "winddown": ("Wind down", "rc"),
}


async def set_routine(user_id: UUID, kind: str, at: Optional[time], weekdays_only: bool) -> dict:
    """Add, change or (with no time) remove a repeating slot. Returns every slot."""
    connection = await _connection(user_id, "calendar")
    title, prefix = ROUTINES[kind]
    event_id = f"{prefix}{user_id.hex}"
    routines = json.loads(connection["routines"])
    if at is None:
        await _delete_event(connection, event_id)
        routines.pop(kind, None)
    else:
        first = date.today()
        if datetime.combine(first, at) <= datetime.now():
            first += timedelta(days=1)
        while weekdays_only and first.weekday() > 4:
            first += timedelta(days=1)
        body = event_body(title, first, at)
        end = datetime.combine(first, at) + timedelta(minutes=15)
        body["end"]["dateTime"] = end.isoformat()
        body["reminders"]["overrides"][0]["minutes"] = 0
        body["transparency"] = "transparent"  # doesn't mark them as busy
        body["recurrence"] = ["RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR" if weekdays_only else "RRULE:FREQ=DAILY"]
        await _put_event(connection, event_id, body)
        routines[kind] = {"time": at.strftime("%H:%M"), "weekdays_only": weekdays_only}
    await db.update_google_connection(user_id, "routines", json.dumps(routines))
    return routines


# --- reading the week ahead ---

async def upcoming(user_id: UUID, days: int = 7) -> list[dict]:
    """Events from their main calendar: [{title, day, at}]. Empty when not allowed or on any failure."""
    cached = _upcoming.get(user_id)
    if cached and cached[0] > _time.monotonic():
        return cached[1]
    try:
        connection = await _connection(user_id, "calendar_read")
        now = datetime.now().astimezone()
        data = await _call(
            connection, "GET", "/calendar/v3/calendars/primary/events",
            params={
                "timeMin": now.isoformat(), "timeMax": (now + timedelta(days=days)).isoformat(),
                "singleEvents": "true", "orderBy": "startTime", "maxResults": "15", "timeZone": TIMEZONE,
            },
            timeout=5.0,
        )
    except GoogleError as exc:
        if not isinstance(exc, NotConnected):
            logger.info("Could not read the calendar: %s", exc)
        return []
    events = []
    for item in data.get("items", []):
        start, title = item.get("start", {}), " ".join((item.get("summary") or "").split())[:80]
        if not title or item.get("eventType") in ("birthday", "workingLocation"):
            continue
        if "dateTime" in start:
            at = datetime.fromisoformat(start["dateTime"]).replace(tzinfo=None)
            events.append({"title": title, "day": at.date(), "at": at.time()})
        elif "date" in start:
            # A multi-day event that already began still counts as today.
            events.append({"title": title, "day": max(date.fromisoformat(start["date"]), now.date()), "at": None})
    if len(_upcoming) > 500:
        _upcoming.clear()
    _upcoming[user_id] = (_time.monotonic() + 300, events)
    return events


def forget(user_id: UUID) -> None:
    _access.pop(user_id, None)
    _upcoming.pop(user_id, None)


# --- diary copy in Drive ---

def diary_html(pages: list[dict]) -> str:
    parts = ["<html><head><meta charset='utf-8'></head><body><h1>My HealAura diary</h1>"]
    for page in reversed(pages):  # newest first
        day = page["day"]
        parts.append(f"<h2>{day:%A}, {day.day} {day:%B %Y}: {escape(page['title'])}</h2>")
        if page["mood"]:
            parts.append(f"<p><i>Mood: {escape(page['mood'])}</i></p>")
        parts += [f"<p>{escape(p)}</p>" for p in page["body"].split("\n") if p.strip()]
        for label, items in (("Moments worth keeping", page["highlights"]), ("Coming up", page["looking_ahead"])):
            if items:
                parts.append(f"<p><b>{label}</b></p><ul>{''.join(f'<li>{escape(i)}</li>' for i in items)}</ul>")
    return "".join(parts) + "</body></html>"


async def export_diary(user_id: UUID, pages: list[dict]) -> str:
    """Write the diary to one Google Doc in their Drive, updating it next time. Returns its link."""
    connection = await _connection(user_id, "drive")
    boundary = secrets.token_hex(16)

    def request(metadata: dict) -> dict:
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(metadata)}\r\n"
            f"--{boundary}\r\nContent-Type: text/html; charset=UTF-8\r\n\r\n{diary_html(pages)}\r\n--{boundary}--"
        )
        return {
            "content": body.encode(),
            "headers": {"Content-Type": f"multipart/related; boundary={boundary}"},
            "params": {"uploadType": "multipart", "fields": "id,webViewLink,trashed"},
            "timeout": 60.0,
        }

    if connection["diary_file_id"]:
        try:
            path = f"/upload/drive/v3/files/{quote(connection['diary_file_id'], safe='')}"
            saved = await _call(connection, "PATCH", path, **request({}))
            if not saved.get("trashed"):
                return saved["webViewLink"]
        except GoogleError as exc:
            if exc.status != 404:
                raise
    made = await _call(
        connection, "POST", "/upload/drive/v3/files",
        **request({"name": "HealAura diary", "mimeType": "application/vnd.google-apps.document"}),
    )
    await db.update_google_connection(user_id, "diary_file_id", made["id"])
    return made["webViewLink"]
