"""Accounts: sign-up with email verification, sign-in, sign-out.

Sign-up is three steps so that every account has an email that its owner
actually controls (well-being check-ins go to it):
  1. POST /auth/register/start     {email}            -> a 6-digit code is emailed
  2. POST /auth/register/verify    {email, code}      -> a short-lived signup token
  3. POST /auth/register/complete  {token, username, password} -> account + session

Forgot password:
  1. POST /auth/password/forgot    {email}                 -> a 6-digit code is emailed
  2. POST /auth/password/reset     {email, code, password} -> new password + session
"""

import hashlib
import logging
import secrets
from datetime import datetime, timezone

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException

import auth
import db
import email_client
import emails
from models import (
    LANGUAGES,
    EmailStartRequest,
    ProfileIn,
    LoginRequest,
    LoginResponse,
    PasswordResetRequest,
    RegisterCompleteRequest,
    RegisterStartRequest,
    RegisterStartResponse,
    RegisterVerifyRequest,
    RegisterVerifyResponse,
    UserOut,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

CODE_TTL_MINUTES = 10
RESEND_AFTER_SECONDS = 60
MAX_CODE_ATTEMPTS = 5
SIGNUP_TOKEN_TTL_MINUTES = 30
MAX_RESET_CODES_PER_DAY = 10  # with MAX_CODE_ATTEMPTS, caps guesses at an account's code


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _code_hash(email: str, code: str) -> str:
    return _hash(f"{email}:{code}")


async def _start_session(record: dict) -> LoginResponse:
    token = auth.new_token()
    await db.create_session(token, record["id"])
    return LoginResponse(token=token, user=UserOut.model_validate(record))


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest) -> LoginResponse:
    """Sign in with a username or the registered email, plus password."""
    record = await db.fetch_user_auth(payload.username.strip())
    if not record or not auth.verify_password(payload.password, record["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid username/email or password")
    return await _start_session(record)


@router.post("/logout")
async def logout(authorization: str = Header(default="")) -> dict:
    if authorization.lower().startswith("bearer "):
        await db.delete_session(authorization.split(" ", 1)[1].strip())
    return {"status": "ok"}


@router.get("/me", response_model=UserOut)
async def me(user: UserOut = Depends(auth.get_current_user)) -> UserOut:
    return user


# --- sign-up ---

@router.post("/register/start", response_model=RegisterStartResponse)
async def register_start(payload: RegisterStartRequest) -> RegisterStartResponse:
    """Email a 6-digit code to the address being registered."""
    email = payload.email
    if await db.email_registered(email):
        raise HTTPException(status_code=409, detail="An account with this email already exists. Sign in instead.")

    return await _send_code(email)


@router.post("/register/verify", response_model=RegisterVerifyResponse)
async def register_verify(payload: RegisterVerifyRequest) -> RegisterVerifyResponse:
    """Check the emailed code; on a match, hand back a token to finish sign-up."""
    email = payload.email
    await _check_code(email, payload.code)

    token = secrets.token_urlsafe(32)
    await db.mark_verified(email, _hash(token), SIGNUP_TOKEN_TTL_MINUTES)
    return RegisterVerifyResponse(signup_token=token)


@router.post("/register/complete", response_model=LoginResponse)
async def register_complete(payload: RegisterCompleteRequest) -> LoginResponse:
    """Create the account for a verified email and sign the user in."""
    record = await db.fetch_verification_by_token(_hash(payload.signup_token))
    if not record:
        raise HTTPException(status_code=400, detail="Your verification has expired. Please start again.")

    username = payload.username.strip()
    if await db.username_taken(username):
        raise HTTPException(status_code=409, detail="That username is taken. Try another.")
    try:
        user = await db.create_user(username, auth.hash_password(payload.password), record["email"])
    except asyncpg.UniqueViolationError as exc:
        raise HTTPException(status_code=409, detail="That username or email is already registered.") from exc
    await db.delete_verification(record["email"])

    token = auth.new_token()
    await db.create_session(token, user.id)
    logger.info("New account registered: %s", username)
    return LoginResponse(token=token, user=user)


# --- forgot password ---

@router.post("/password/forgot", response_model=RegisterStartResponse)
async def forgot_password(payload: EmailStartRequest) -> RegisterStartResponse:
    """Email a reset code. The answer is the same whether or not the account exists."""
    answer = RegisterStartResponse(
        delivery="email" if email_client.configured() else "log", expires_in_minutes=CODE_TTL_MINUTES
    )
    user = await db.fetch_user_auth(payload.email)
    if user is None:
        return answer
    code = f"{secrets.randbelow(1_000_000):06d}"
    if not await db.start_password_reset(
        user["id"], _code_hash(payload.email, code), CODE_TTL_MINUTES, RESEND_AFTER_SECONDS, MAX_RESET_CODES_PER_DAY
    ):
        logger.info("Password reset code not sent (one was just sent, or the daily limit was reached)")
        return answer
    if not email_client.configured():
        logger.warning("SMTP not configured. Password reset code for %s: %s", payload.email, code)
        return answer
    try:
        await email_client.send_email(user["email"], *emails.password_reset_code(code, CODE_TTL_MINUTES))
    except RuntimeError as exc:
        await db.allow_reset_resend(user["id"])
        raise HTTPException(status_code=502, detail="We couldn't send the email. Please try again.") from exc
    return answer


@router.post("/password/reset", response_model=LoginResponse)
async def reset_password(payload: PasswordResetRequest) -> LoginResponse:
    """Set a new password with the emailed code. Signs out every other device and signs in here."""
    invalid = HTTPException(
        status_code=400, detail="That code is wrong or has expired. Check it, or ask for a new one."
    )
    user = await db.fetch_user_auth(payload.email)
    if user is None:
        raise invalid
    expected = await db.use_reset_attempt(user["id"], MAX_CODE_ATTEMPTS)
    if expected is None or not secrets.compare_digest(expected, _code_hash(payload.email, payload.code.strip())):
        raise invalid
    if not await db.finish_password_reset(user["id"], expected, auth.hash_password(payload.password)):
        raise invalid
    logger.info("Password reset for %s", user["username"])
    return await _start_session(user)


# --- profile (also how existing accounts finish setting up) ---

@router.get("/languages")
async def languages() -> list[dict]:
    return [{"code": code, "label": label} for code, label in LANGUAGES.items()]


@router.put("/profile", response_model=UserOut)
async def update_profile(payload: ProfileIn, user: UserOut = Depends(auth.get_current_user)) -> UserOut:
    """Save what to call the person, the language they speak, and their interests."""
    name = (payload.preferred_name or "").strip() or None
    await db.update_profile(user.id, name, payload.language, payload.interests)
    record = await db.fetch_user_auth(user.username)
    return UserOut.model_validate(record)


async def _send_code(email: str) -> RegisterStartResponse:
    """Shared by sign-up and add-email: rate-limit, store and send a 6-digit code."""
    existing = await db.fetch_verification(email)
    if existing:
        wait = RESEND_AFTER_SECONDS - (datetime.now(timezone.utc) - existing["sent_at"]).total_seconds()
        if wait > 0:
            raise HTTPException(status_code=429, detail=f"Please wait {int(wait) + 1}s before asking for a new code.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    await db.upsert_verification(email, _code_hash(email, code), CODE_TTL_MINUTES)
    if not email_client.configured():
        logger.warning("SMTP not configured. Verification code for %s: %s", email, code)
        return RegisterStartResponse(delivery="log", expires_in_minutes=CODE_TTL_MINUTES)
    subject, text, html = emails.verification_code(code, CODE_TTL_MINUTES)
    try:
        await email_client.send_email(email, subject, text, html)
    except RuntimeError as exc:
        await db.delete_verification(email)
        raise HTTPException(status_code=502, detail="We couldn't send the email. Check the address and try again.") from exc
    return RegisterStartResponse(delivery="email", expires_in_minutes=CODE_TTL_MINUTES)


async def _check_code(email: str, code: str) -> None:
    record = await db.fetch_verification(email)
    if not record or record["expires_at"] <= datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="That code has expired. Ask for a new one.")
    if record["attempts"] >= MAX_CODE_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Too many tries. Ask for a new code.")
    if not secrets.compare_digest(record["code_hash"], _code_hash(email, code.strip())):
        await db.record_failed_attempt(email)
        left = MAX_CODE_ATTEMPTS - record["attempts"] - 1
        raise HTTPException(status_code=400, detail=f"That code doesn't match. {left} tries left.")


@router.post("/email/start", response_model=RegisterStartResponse)
async def add_email_start(
    payload: EmailStartRequest, user: UserOut = Depends(auth.get_current_user)
) -> RegisterStartResponse:
    """Existing accounts without an email: send a code to the address they want to add."""
    if await db.email_registered(payload.email):
        raise HTTPException(status_code=409, detail="That email is already used by another account.")
    return await _send_code(payload.email)


@router.post("/email/verify", response_model=UserOut)
async def add_email_verify(
    payload: RegisterVerifyRequest, user: UserOut = Depends(auth.get_current_user)
) -> UserOut:
    await _check_code(payload.email, payload.code)
    try:
        await db.set_email(user.id, payload.email)
    except asyncpg.UniqueViolationError as exc:
        raise HTTPException(status_code=409, detail="That email is already used by another account.") from exc
    await db.delete_verification(payload.email)
    return UserOut.model_validate(await db.fetch_user_auth(user.username))
