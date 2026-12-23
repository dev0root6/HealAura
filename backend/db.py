import hashlib
import logging
import os
import socket
from datetime import date, time
from typing import Optional
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo

import asyncpg
from dotenv import load_dotenv

from models import ChannelOut, CommunityMessageOut, EntryOut, FriendOut, MessageOut, PlaceOut, Segment, UserOut

load_dotenv()

logger = logging.getLogger(__name__)

DATABASE_URL = os.getenv("NEON_DATABASE_URL")
# Community messages and images live this long, then they are deleted.
COMMUNITY_TTL_HOURS = 24
_pool: Optional[asyncpg.Pool] = None

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    is_admin BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS friends (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS friends_user_idx ON friends (user_id);

CREATE TABLE IF NOT EXISTS entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    raw_text TEXT NOT NULL,
    segment_text TEXT NOT NULL,
    entry_type TEXT NOT NULL,
    sentiment TEXT NOT NULL,
    event_date DATE,
    event_time TIME,
    person TEXT,
    ai_confidence REAL,
    user_confirmed SMALLINT DEFAULT 0,
    corrected_type TEXT,
    corrected_sentiment TEXT,
    alert_sent BOOLEAN DEFAULT FALSE,
    is_fallback BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'entry',
    needs_support BOOLEAN NOT NULL DEFAULT FALSE,
    language_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS messages_created_at_idx ON messages (created_at);

CREATE TABLE IF NOT EXISTS community_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    handle TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS community_created_at_idx ON community_messages (created_at);

-- Added after the first tables were created, so apply them separately too.
ALTER TABLE entries ADD COLUMN IF NOT EXISTS is_fallback BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE entries ADD COLUMN IF NOT EXISTS message_id UUID REFERENCES messages (id) ON DELETE SET NULL;
ALTER TABLE messages ADD COLUMN IF NOT EXISTS language_code TEXT;

-- Per-user ownership, added after the app went multi-user.
ALTER TABLE entries ADD COLUMN IF NOT EXISTS user_id UUID REFERENCES users (id) ON DELETE CASCADE;
ALTER TABLE messages ADD COLUMN IF NOT EXISTS user_id UUID REFERENCES users (id) ON DELETE CASCADE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_alert_at TIMESTAMPTZ;
-- Explicit self-harm / suicide disclosure on an assistant turn (see safety.py).
ALTER TABLE messages ADD COLUMN IF NOT EXISTS crisis BOOLEAN NOT NULL DEFAULT FALSE;

-- Self-registration: every new account has a verified email.
ALTER TABLE users ADD COLUMN IF NOT EXISTS email TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS users_email_idx ON users (lower(email)) WHERE email IS NOT NULL;

-- One pending sign-up per email: the emailed code, then a short-lived token
-- that lets the verified address finish creating its account.
CREATE TABLE IF NOT EXISTS email_verifications (
    email TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    attempts SMALLINT NOT NULL DEFAULT 0,
    expires_at TIMESTAMPTZ NOT NULL,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    signup_token_hash TEXT,
    signup_token_expires_at TIMESTAMPTZ
);

-- One pending "forgot password" code per account. Separate from sign-up codes,
-- so a code sent for one purpose can never be used for the other.
CREATE TABLE IF NOT EXISTS password_resets (
    user_id UUID PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    attempts SMALLINT NOT NULL DEFAULT 0,
    expires_at TIMESTAMPTZ NOT NULL,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    day_started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_today SMALLINT NOT NULL DEFAULT 1
);

-- Community companions: AI-written replies, shown with an AI label.
ALTER TABLE community_messages ADD COLUMN IF NOT EXISTS is_bot BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE community_messages ADD COLUMN IF NOT EXISTS reply_to UUID REFERENCES community_messages (id) ON DELETE SET NULL;
-- When HealAura decided whether to reply to a post (once per post).
ALTER TABLE community_messages ADD COLUMN IF NOT EXISTS ai_considered_at TIMESTAMPTZ;

-- When the email reminder for an event went out (once per event).
ALTER TABLE entries ADD COLUMN IF NOT EXISTS reminder_sent_at TIMESTAMPTZ;

-- "Your daily day life": a diary page written from each day's entries.
CREATE TABLE IF NOT EXISTS day_summaries (
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    day DATE NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    mood TEXT,
    highlights TEXT[] NOT NULL DEFAULT '{}',
    looking_ahead TEXT[] NOT NULL DEFAULT '{}',
    entry_count INT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, day)
);

-- Well-being alerts that went out, so the user can see when and to whom.
CREATE TABLE IF NOT EXISTS well_being_alerts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    reason TEXT NOT NULL,            -- 'crisis' | 'sustained' | 'test'
    friends_sent INT NOT NULL DEFAULT 0,
    friends_failed INT NOT NULL DEFAULT 0,
    self_sent BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS well_being_alerts_user_idx ON well_being_alerts (user_id, created_at);

-- Channels (Discord-style). created_by is kept only for rate limits and is
-- never returned by the API, so channels don't de-anonymise anyone.
CREATE TABLE IF NOT EXISTS community_channels (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    position INT NOT NULL DEFAULT 100,
    created_by UUID REFERENCES users (id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO community_channels (slug, name, description, is_default, position) VALUES
    ('general', 'general', 'Say hi, share how today went.', TRUE, 0),
    ('exam-stress', 'exam-stress', 'Exams, deadlines, results: vent and study-buddy here.', TRUE, 1),
    ('placements', 'placements', 'Interviews, rejections, offers, and everything between.', TRUE, 2),
    ('late-night', 'late-night', 'Can''t sleep? Someone else is up too.', TRUE, 3),
    ('small-wins', 'small-wins', 'Got out of bed? Submitted it? Celebrate it here.', TRUE, 4),
    ('vent', 'vent', 'Let it out. No advice unless asked.', TRUE, 5)
ON CONFLICT (slug) DO NOTHING;
ALTER TABLE community_messages ADD COLUMN IF NOT EXISTS channel_id UUID REFERENCES community_channels (id) ON DELETE CASCADE;
UPDATE community_messages SET channel_id = (SELECT id FROM community_channels WHERE slug = 'general')
 WHERE channel_id IS NULL;
CREATE INDEX IF NOT EXISTS community_channel_created_idx ON community_messages (channel_id, created_at);

-- Profile set up after sign-up (or by existing users when prompted).
ALTER TABLE users ADD COLUMN IF NOT EXISTS preferred_name TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS language TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS interests TEXT[] NOT NULL DEFAULT '{}';
ALTER TABLE users ADD COLUMN IF NOT EXISTS onboarded_at TIMESTAMPTZ;
ALTER TABLE users ADD COLUMN IF NOT EXISTS setup_reminder_sent_at TIMESTAMPTZ;

-- Community aliases: a person's chosen public name in the community (unique,
-- case-insensitive). Separate from the login username.
ALTER TABLE users ADD COLUMN IF NOT EXISTS community_alias TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS users_community_alias_idx
    ON users (lower(community_alias)) WHERE community_alias IS NOT NULL;

-- Images shared in the community. Re-encoded on upload (no EXIF/location),
-- and deleted with their messages after 24 hours.
CREATE TABLE IF NOT EXISTS community_images (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    data BYTEA NOT NULL,
    mime TEXT NOT NULL,
    width INT NOT NULL,
    height INT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE community_messages ADD COLUMN IF NOT EXISTS image_id UUID REFERENCES community_images (id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS entries_user_idx ON entries (user_id);
CREATE INDEX IF NOT EXISTS messages_user_idx ON messages (user_id);

-- Open community sockets across all API instances. Rows not refreshed recently
-- belong to an instance that went away (see PRESENCE_TTL_SECONDS).
CREATE TABLE IF NOT EXISTS community_presence (
    conn_id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    handle TEXT NOT NULL,
    channel_id TEXT,
    seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Reminders: a short neutral name (the journal text stays in segment_text), removed
-- without deleting the journal entry, and whether Google Calendar has this version.
ALTER TABLE entries ADD COLUMN IF NOT EXISTS event_title TEXT;
ALTER TABLE entries ADD COLUMN IF NOT EXISTS event_dismissed BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE entries ADD COLUMN IF NOT EXISTS calendar_synced_at TIMESTAMPTZ;
ALTER TABLE entries ADD COLUMN IF NOT EXISTS calendar_link TEXT;

-- Live talk: a reminder read back to the person, waiting for their yes.
CREATE TABLE IF NOT EXISTS pending_actions (
    user_id UUID PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    payload TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Places they asked to remember. No position when the map didn't know the name.
CREATE TABLE IF NOT EXISTS places (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    area TEXT,
    lat DOUBLE PRECISION,
    lon DOUBLE PRECISION,
    osm_ref TEXT,
    list_name TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    mood TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, osm_ref)
);

-- Sign in with Google: which Google identity belongs to which account.
CREATE TABLE IF NOT EXISTS google_identities (
    google_sub TEXT PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A trip to Google's consent page and back, tied to the browser that started it.
-- purpose 'session' is the last step of sign-in: a one-time code for the app.
CREATE TABLE IF NOT EXISTS google_flows (
    token_hash TEXT PRIMARY KEY,
    browser_hash TEXT NOT NULL,
    purpose TEXT NOT NULL,
    user_id UUID REFERENCES users (id) ON DELETE CASCADE,
    code_verifier TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Optional Google access (Calendar, Drive), separate from sign-in. The refresh
-- token is encrypted, and NULL once Google says the person must reconnect.
CREATE TABLE IF NOT EXISTS google_connections (
    user_id UUID PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    google_sub TEXT NOT NULL,
    google_email TEXT NOT NULL,
    refresh_token TEXT,
    scopes TEXT[] NOT NULL DEFAULT '{}',
    calendar_id TEXT,
    diary_file_id TEXT,
    routines TEXT NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Automatic diary backup to Drive: 'daily', 'weekly', 'monthly', or NULL for off.
ALTER TABLE google_connections ADD COLUMN IF NOT EXISTS backup_every TEXT;
ALTER TABLE google_connections ADD COLUMN IF NOT EXISTS backup_last_at TIMESTAMPTZ;
ALTER TABLE google_connections ADD COLUMN IF NOT EXISTS backup_tried_at TIMESTAMPTZ;
ALTER TABLE google_connections ADD COLUMN IF NOT EXISTS backup_problem TEXT;

-- What a moment was about (models.TOPICS), and whether an earlier correction shaped the reading.
ALTER TABLE entries ADD COLUMN IF NOT EXISTS topic TEXT;
ALTER TABLE entries ADD COLUMN IF NOT EXISTS learned BOOLEAN NOT NULL DEFAULT FALSE;

-- "How did it go?" after an event: when it was answered (or waved away), and the answer.
ALTER TABLE entries ADD COLUMN IF NOT EXISTS followed_up_at TIMESTAMPTZ;
ALTER TABLE entries ADD COLUMN IF NOT EXISTS felt_after TEXT;

-- Waiting for the person's yes before their friends are emailed. No answer means no email.
CREATE TABLE IF NOT EXISTS friend_asks (
    user_id UUID PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Community moderation. Reports disappear with their message after 24 hours.
ALTER TABLE community_messages ADD COLUMN IF NOT EXISTS hidden_at TIMESTAMPTZ;
ALTER TABLE community_messages ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;
CREATE TABLE IF NOT EXISTS community_reports (
    message_id UUID NOT NULL REFERENCES community_messages (id) ON DELETE CASCADE,
    reporter_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (message_id, reporter_id)
);

CREATE TABLE IF NOT EXISTS safety_plans (
    user_id UUID PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    plan TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- The latest weekly reflection, rewritten only when there is something new.
CREATE TABLE IF NOT EXISTS week_reflections (
    user_id UUID PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL,
    summary TEXT NOT NULL,
    wins TEXT[] NOT NULL DEFAULT '{}'
);
"""
# Lets every start after the first skip the DDL above (Vercel starts instances often).
_SCHEMA_HASH = hashlib.sha256(SCHEMA_SQL.encode()).hexdigest()
_SCHEMA_LOCK = 4825001

PRESENCE_TTL_SECONDS = 60


# The students' day, not UTC's. Written into each query because Neon's pooled
# endpoint ignores a time zone set on the connection. ZoneInfo rejects anything
# that isn't a real zone name, so it is safe to put in SQL.
_ZONE = ZoneInfo(os.getenv("REMINDER_TIMEZONE", "Asia/Kolkata")).key
_DAY = f"(created_at AT TIME ZONE '{_ZONE}')::date"
_TODAY = f"(now() AT TIME ZONE '{_ZONE}')::date"


def _connect_url(direct: bool = False) -> str:
    """DATABASE_URL, optionally bypassing Neon's pooler, and pinned to the host's IPv4 address when NEON_FORCE_IPV4 is set.

    Some networks hand out an IPv6 route that doesn't actually carry traffic, so
    connecting by hostname hangs. Connecting by IP drops TLS SNI, which Neon uses
    to pick the endpoint, so the endpoint id is passed as a connection option.
    """
    url = DATABASE_URL
    if direct:
        host = urlsplit(url).hostname
        url = url.replace(host, host.replace("-pooler", "", 1), 1)
    if os.getenv("NEON_FORCE_IPV4", "").lower() not in ("1", "true", "yes"):
        return url
    host = urlsplit(url).hostname
    ip = socket.getaddrinfo(host, 5432, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    endpoint = host.split(".")[0].removesuffix("-pooler")
    sep = "&" if "?" in url else "?"
    return url.replace(host, ip, 1) + f"{sep}options=endpoint%3D{endpoint}"


async def get_pool() -> asyncpg.Pool:
    """Return the shared connection pool, creating it if necessary."""
    global _pool
    if _pool is None:
        if not DATABASE_URL:
            raise RuntimeError("NEON_DATABASE_URL is not set in .env")
        # statement_cache_size=0: Neon's pooled endpoint shares server connections,
        # so cached prepared statements go stale after a schema change (e.g. a new
        # column) and fail with InvalidCachedStatementError.
        _pool = await asyncpg.create_pool(
            _connect_url(), min_size=1, max_size=10, statement_cache_size=0,
        )
    return _pool


async def init_db() -> None:
    """Create the connection pool and ensure tables. Accounts come from sign-up."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            # One instance at a time; the lock is released at commit.
            await conn.execute(f"SELECT pg_advisory_xact_lock({_SCHEMA_LOCK})")
            await conn.execute("CREATE TABLE IF NOT EXISTS schema_state (hash TEXT NOT NULL)")
            if await conn.fetchval("SELECT hash FROM schema_state") != _SCHEMA_HASH:
                await conn.execute(SCHEMA_SQL)
                await conn.execute("DELETE FROM schema_state")
                await conn.execute("INSERT INTO schema_state (hash) VALUES ($1)", _SCHEMA_HASH)
    logger.info("Database ready")


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def check_health() -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.fetchval("SELECT 1")
    return True


async def insert_segments(
    user_id: UUID,
    raw_text: str,
    segments: list[Segment],
    *,
    is_fallback: bool = False,
    message_id: Optional[UUID] = None,
) -> list[EntryOut]:
    """Persist all classified segments for one raw entry, returning stored rows."""
    pool = await get_pool()
    rows = []
    async with pool.acquire() as conn:
        async with conn.transaction():
            for seg in segments:
                row = await conn.fetchrow(
                    """
                    INSERT INTO entries (
                        user_id, raw_text, segment_text, entry_type, sentiment,
                        event_date, event_time, person, ai_confidence,
                        is_fallback, message_id, topic, learned
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                    RETURNING *
                    """,
                    user_id,
                    raw_text,
                    seg.segment_text,
                    seg.type,
                    seg.sentiment,
                    seg.event_date,
                    seg.event_time,
                    seg.person,
                    seg.ai_confidence,
                    is_fallback,
                    message_id,
                    seg.topic,
                    seg.learned,
                )
                rows.append(EntryOut.model_validate(dict(row)))
    return rows


async def fetch_entries_by_date(user_id: UUID, day: date) -> list[EntryOut]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.fetch(
            f"""
            SELECT * FROM entries
            WHERE user_id = $1 AND {_DAY} = $2::date
            ORDER BY created_at ASC
            """,
            user_id,
            day,
        )
    return [EntryOut.model_validate(dict(r)) for r in result]


async def fetch_upcoming_events(user_id: UUID) -> list[EntryOut]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.fetch(
            f"""
            SELECT * FROM entries
            WHERE user_id = $1
              AND COALESCE(corrected_type, entry_type) = 'event'
              AND event_date IS NOT NULL
              AND event_date >= {_TODAY}
              AND NOT event_dismissed
            ORDER BY event_date ASC, event_time ASC NULLS LAST
            """,
            user_id,
        )
    return [EntryOut.model_validate(dict(r)) for r in result]

async def sentiment_counts_by_day(user_id: UUID, start: date) -> list[dict]:
    """Per-day counts of segments by effective (user-corrected if any) sentiment."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT {_DAY} AS day,
                   COALESCE(corrected_sentiment, sentiment) AS sentiment,
                   COUNT(*) AS n
            FROM entries
            WHERE user_id = $1 AND {_DAY} >= $2::date
            GROUP BY 1, 2
            ORDER BY 1
            """,
            user_id,
            start,
        )
    return [dict(r) for r in rows]


async def update_entry(
    user_id: UUID,
    entry_id: UUID,
    *,
    corrected_type: Optional[str] = None,
    corrected_sentiment: Optional[str] = None,
    topic: Optional[str] = None,
) -> Optional[EntryOut]:
    """Record a user correction/confirmation for one of the user's entries.

    Passing no correction marks the entry confirmed as-is. Returns None if the
    entry does not exist or is not owned by this user.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            UPDATE entries
            SET corrected_type = COALESCE($3, corrected_type),
                corrected_sentiment = COALESCE($4, corrected_sentiment),
                topic = COALESCE($5, topic),
                user_confirmed = 1
            WHERE id = $2 AND user_id = $1
            RETURNING *
            """,
            user_id,
            entry_id,
            corrected_type,
            corrected_sentiment,
            topic,
        )
    return EntryOut.model_validate(dict(row)) if row else None


async def insert_message(
    user_id: UUID,
    role: str,
    content: str,
    *,
    kind: str = "entry",
    needs_support: bool = False,
    crisis: bool = False,
    language_code: Optional[str] = None,
) -> MessageOut:
    """Append one turn to a user's conversation thread."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO messages (user_id, role, content, kind, needs_support, crisis, language_code)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            RETURNING *
            """,
            user_id,
            role,
            content,
            kind,
            needs_support,
            crisis,
            language_code,
        )
    return MessageOut.model_validate(dict(row))


async def recent_conversation(user_id: UUID, limit: int = 12) -> list[tuple[str, str]]:
    """Today's latest (role, content) turns, oldest first, for conversation mode."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT role, content FROM (
                SELECT role, content, created_at FROM messages
                WHERE user_id = $1 AND {_DAY} = {_TODAY} AND kind = 'entry'
                ORDER BY created_at DESC LIMIT $2
            ) recent ORDER BY created_at ASC
            """,
            user_id,
            limit,
        )
    return [(r["role"], r["content"]) for r in rows]


async def fetch_messages_by_date(user_id: UUID, day: date) -> list[MessageOut]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.fetch(
            f"""
            SELECT * FROM messages
            WHERE user_id = $1 AND {_DAY} = $2::date
            ORDER BY created_at ASC
            """,
            user_id,
            day,
        )
    return [MessageOut.model_validate(dict(r)) for r in result]


# --- users / auth ---

async def create_user(username: str, password_hash: str, email: str) -> UserOut:
    """Insert a new account. Raises asyncpg.UniqueViolationError on a taken username/email."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO users (username, password_hash, email)
            VALUES ($1, $2, $3)
            RETURNING id, username, email, is_admin, created_at, preferred_name, language, interests, onboarded_at
            """,
            username,
            password_hash,
            email,
        )
    return UserOut.model_validate(dict(row))


async def fetch_user_auth(login: str) -> Optional[dict]:
    """Look a user up by username, or by email when the login contains '@'."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        if "@" in login:
            row = await conn.fetchrow("SELECT * FROM users WHERE lower(email) = lower($1)", login)
        else:
            row = await conn.fetchrow("SELECT * FROM users WHERE username = $1", login)
    return dict(row) if row else None


async def username_taken(username: str) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return bool(await conn.fetchval("SELECT 1 FROM users WHERE lower(username) = lower($1)", username))


async def email_registered(email: str) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return bool(await conn.fetchval("SELECT 1 FROM users WHERE lower(email) = lower($1)", email))


# --- email verification (sign-up) ---

async def fetch_verification(email: str) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM email_verifications WHERE email = $1", email)
    return dict(row) if row else None


async def upsert_verification(email: str, code_hash: str, ttl_minutes: int) -> None:
    """Store a fresh code for this email, replacing any earlier one."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO email_verifications (email, code_hash, expires_at)
            VALUES ($1, $2, now() + make_interval(mins => $3))
            ON CONFLICT (email) DO UPDATE
               SET code_hash = EXCLUDED.code_hash, attempts = 0,
                   expires_at = EXCLUDED.expires_at, sent_at = now(),
                   signup_token_hash = NULL, signup_token_expires_at = NULL
            """,
            email,
            code_hash,
            ttl_minutes,
        )


async def record_failed_attempt(email: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE email_verifications SET attempts = attempts + 1 WHERE email = $1", email
        )


async def mark_verified(email: str, token_hash: str, ttl_minutes: int) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE email_verifications
               SET signup_token_hash = $2,
                   signup_token_expires_at = now() + make_interval(mins => $3)
             WHERE email = $1
            """,
            email,
            token_hash,
            ttl_minutes,
        )


async def fetch_verification_by_token(token_hash: str) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT * FROM email_verifications
             WHERE signup_token_hash = $1 AND signup_token_expires_at > now()
            """,
            token_hash,
        )
    return dict(row) if row else None


async def delete_verification(email: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM email_verifications WHERE email = $1", email)


# --- forgot password ---

async def start_password_reset(
    user_id: UUID, code_hash: str, ttl_minutes: int, resend_seconds: int, max_per_day: int
) -> bool:
    """Store a fresh code. False (keeping the old one) if one was just sent or too many were today."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return bool(
            await conn.fetchval(
                """
                INSERT INTO password_resets AS r (user_id, code_hash, expires_at)
                VALUES ($1, $2, now() + make_interval(mins => $3))
                ON CONFLICT (user_id) DO UPDATE
                   SET code_hash = EXCLUDED.code_hash, attempts = 0,
                       expires_at = EXCLUDED.expires_at, sent_at = now(),
                       day_started_at = CASE WHEN r.day_started_at < now() - interval '1 day'
                                             THEN now() ELSE r.day_started_at END,
                       sent_today = CASE WHEN r.day_started_at < now() - interval '1 day'
                                         THEN 1 ELSE r.sent_today + 1 END
                 WHERE r.sent_at <= now() - make_interval(secs => $4)
                   AND (r.sent_today < $5 OR r.day_started_at < now() - interval '1 day')
                RETURNING TRUE
                """,
                user_id, code_hash, ttl_minutes, resend_seconds, max_per_day,
            )
        )


async def allow_reset_resend(user_id: UUID) -> None:
    """The email failed: drop the code and let the person ask again right away."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE password_resets SET expires_at = now(), sent_at = '-infinity' WHERE user_id = $1", user_id
        )


async def use_reset_attempt(user_id: UUID, max_attempts: int) -> Optional[str]:
    """Spend one guess and return the code hash to compare, or None if expired or out of guesses."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval(
            """
            UPDATE password_resets SET attempts = attempts + 1
             WHERE user_id = $1 AND expires_at > now() AND attempts < $2
            RETURNING code_hash
            """,
            user_id, max_attempts,
        )


async def finish_password_reset(user_id: UUID, code_hash: str, password_hash: str) -> bool:
    """Use up the code, change the password and sign out every device. False if the code was already used."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            # Expire rather than delete, so the daily limit keeps counting.
            used = await conn.fetchval(
                """
                UPDATE password_resets SET expires_at = now()
                 WHERE user_id = $1 AND code_hash = $2 AND expires_at > now()
                RETURNING TRUE
                """,
                user_id, code_hash,
            )
            if not used:
                return False
            await conn.execute("UPDATE users SET password_hash = $2 WHERE id = $1", user_id, password_hash)
            await conn.execute("DELETE FROM sessions WHERE user_id = $1", user_id)
    return True


async def fetch_user_by_token(token: str) -> Optional[UserOut]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT u.id, u.username, u.email, u.is_admin, u.created_at,
                   u.preferred_name, u.language, u.interests, u.onboarded_at
            FROM sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token = $1
            """,
            token,
        )
    return UserOut.model_validate(dict(row)) if row else None


async def create_session(token: str, user_id: UUID) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO sessions (token, user_id) VALUES ($1, $2)", token, user_id
        )


async def delete_session(token: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM sessions WHERE token = $1", token)


async def add_friend(user_id: UUID, name: str, email: str) -> FriendOut:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO friends (user_id, name, email)
            VALUES ($1, $2, $3)
            RETURNING id, name, email, created_at
            """,
            user_id,
            name,
            email,
        )
    return FriendOut.model_validate(dict(row))


async def list_friends(user_id: UUID) -> list[FriendOut]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, name, email, created_at FROM friends WHERE user_id = $1 ORDER BY created_at ASC",
            user_id,
        )
    return [FriendOut.model_validate(dict(r)) for r in rows]


async def delete_friend(user_id: UUID, friend_id: UUID) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute(
            "DELETE FROM friends WHERE id = $1 AND user_id = $2", friend_id, user_id
        )
    return result.endswith("1")


# --- auto-alert agent support ---

async def count_recent_negative(user_id: UUID, hours: int = 24) -> tuple[int, int]:
    """Return (negative_segment_count, total_segment_count) in the recent window."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT
                COUNT(*) FILTER (
                    WHERE COALESCE(corrected_sentiment, sentiment) = 'negative'
                ) AS negatives,
                COUNT(*) AS total
            FROM entries
            WHERE user_id = $1 AND created_at >= now() - ($2 || ' hours')::interval
            """,
            user_id,
            str(hours),
        )
    return int(row["negatives"]), int(row["total"])


async def record_alert(
    user_id: UUID, reason: str, friends_sent: int, friends_failed: int, self_sent: bool
) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO well_being_alerts (user_id, reason, friends_sent, friends_failed, self_sent)
            VALUES ($1, $2, $3, $4, $5)
            """,
            user_id, reason, friends_sent, friends_failed, self_sent,
        )


async def list_alerts(user_id: UUID, limit: int = 10) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT reason, friends_sent, friends_failed, self_sent, created_at
            FROM well_being_alerts WHERE user_id = $1
            ORDER BY created_at DESC LIMIT $2
            """,
            user_id, limit,
        )
    return [dict(r) for r in rows]


async def last_alert_with_reason(user_id: UUID, reason: str):
    """When an alert of this kind ('crisis', 'sustained') last actually reached someone."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval(
            """
            SELECT MAX(created_at) FROM well_being_alerts
            WHERE user_id = $1 AND reason = $2 AND (friends_sent > 0 OR self_sent)
            """,
            user_id,
            reason,
        )


async def last_alert_at(user_id: UUID):
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval("SELECT last_alert_at FROM users WHERE id = $1", user_id)


async def mark_alert_sent(user_id: UUID) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE users SET last_alert_at = now() WHERE id = $1", user_id
        )


async def alert_allowed(user_id: UUID, cooldown_hours: int = 12) -> bool:
    """True if no alert has been sent within the cooldown window."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        last = await conn.fetchval("SELECT last_alert_at FROM users WHERE id = $1", user_id)
    if last is None:
        return True
    from datetime import datetime, timedelta, timezone

    return datetime.now(timezone.utc) - last >= timedelta(hours=cooldown_hours)


async def insert_community_message(
    channel_id: UUID,
    handle: str,
    content: str,
    *,
    is_bot: bool = False,
    reply_to: Optional[UUID] = None,
    image_id: Optional[UUID] = None,
) -> CommunityMessageOut:
    """Post one message to a community channel under the author's alias."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO community_messages (channel_id, handle, content, is_bot, reply_to, image_id)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING *
            """,
            channel_id,
            handle,
            content,
            is_bot,
            reply_to,
            image_id,
        )
    return CommunityMessageOut.model_validate(dict(row))


async def fetch_community_messages(
    channel_id: UUID, limit: int = 100, viewer: Optional[UUID] = None
) -> list[CommunityMessageOut]:
    """Return a channel's most recent messages, oldest first, without any hidden for everyone or by the viewer."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.fetch(
            """
            SELECT * FROM (
                SELECT * FROM community_messages
                WHERE channel_id = $1 AND created_at > now() - make_interval(hours => $3)
                  AND hidden_at IS NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM community_reports r
                      WHERE r.message_id = community_messages.id AND r.reporter_id = $4 AND r.reason <> 'worried'
                  )
                ORDER BY created_at DESC
                LIMIT $2
            ) recent
            ORDER BY created_at ASC
            """,
            channel_id,
            limit,
            COMMUNITY_TTL_HOURS,
            viewer,
        )
    return [CommunityMessageOut.model_validate(dict(r)) for r in result]


# --- community channels ---

async def list_channels() -> list[ChannelOut]:
    """All channels: defaults first (in their set order), then newest activity first."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT c.id, c.slug, c.name, c.description, c.is_default, c.created_at,
                   MAX(m.created_at) AS last_message_at,
                   COUNT(m.id) AS message_count
            FROM community_channels c
            LEFT JOIN community_messages m
                   ON m.channel_id = c.id AND m.created_at > now() - make_interval(hours => $1)
            GROUP BY c.id
            ORDER BY c.is_default DESC, c.position ASC,
                     MAX(m.created_at) DESC NULLS LAST, c.created_at DESC
            """,
            COMMUNITY_TTL_HOURS,
        )
    return [ChannelOut.model_validate(dict(r)) for r in rows]


async def get_channel(channel_id: UUID) -> Optional[ChannelOut]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT id, slug, name, description, is_default, created_at,
                   NULL::timestamptz AS last_message_at, 0 AS message_count
            FROM community_channels WHERE id = $1
            """,
            channel_id,
        )
    return ChannelOut.model_validate(dict(row)) if row else None


async def create_channel(slug: str, description: str, created_by: UUID) -> ChannelOut:
    """Raises asyncpg.UniqueViolationError if the slug exists."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO community_channels (slug, name, description, created_by)
            VALUES ($1, $1, $2, $3)
            RETURNING id, slug, name, description, is_default, created_at,
                      NULL::timestamptz AS last_message_at, 0 AS message_count
            """,
            slug,
            description,
            created_by,
        )
    return ChannelOut.model_validate(dict(row))


async def channels_created_since(user_id: UUID, hours: int) -> int:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return int(
            await conn.fetchval(
                """
                SELECT COUNT(*) FROM community_channels
                WHERE created_by = $1 AND created_at >= now() - make_interval(hours => $2)
                """,
                user_id,
                hours,
            )
        )


async def recent_human_handles(channel_id: UUID, minutes: int) -> set[str]:
    """Handles of people (not companions) who posted in a channel recently."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT DISTINCT handle FROM community_messages
            WHERE channel_id = $1 AND NOT is_bot
              AND created_at >= now() - make_interval(mins => $2)
            """,
            channel_id,
            minutes,
        )
    return {r["handle"] for r in rows}


async def get_community_message(message_id: UUID) -> Optional[CommunityMessageOut]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM community_messages WHERE id = $1", message_id)
    return CommunityMessageOut.model_validate(dict(row)) if row else None


async def claim_ai_reply(message_id: UUID) -> bool:
    """True the first time it's called for a post, so HealAura never answers one twice."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return bool(
            await conn.fetchval(
                "UPDATE community_messages SET ai_considered_at = now() WHERE id = $1 AND ai_considered_at IS NULL RETURNING TRUE",
                message_id,
            )
        )


async def bot_replies_since(seconds: int) -> int:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "SELECT COUNT(*) FROM community_messages WHERE is_bot AND created_at > now() - make_interval(secs => $1)",
            seconds,
        )


# --- live community across instances ---

async def listen_connection() -> asyncpg.Connection:
    """A dedicated connection for LISTEN, which Neon's pooled endpoint doesn't support."""
    return await asyncpg.connect(_connect_url(direct=True), statement_cache_size=0, timeout=15)


async def notify(channel: str, payload: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("SELECT pg_notify($1, $2)", channel, payload)


async def presence_set(conn_id: UUID, user_id: UUID, handle: str, channel_id: Optional[str]) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO community_presence (conn_id, user_id, handle, channel_id) VALUES ($1, $2, $3, $4)
            ON CONFLICT (conn_id) DO UPDATE
               SET handle = EXCLUDED.handle, channel_id = EXCLUDED.channel_id, seen_at = now()
            """,
            conn_id, user_id, handle, channel_id,
        )


async def presence_rename(user_id: UUID, handle: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE community_presence SET handle = $2 WHERE user_id = $1", user_id, handle)


async def presence_remove(conn_id: UUID) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM community_presence WHERE conn_id = $1", conn_id)


async def presence_refresh(conn_ids: list[UUID]) -> None:
    """Keep these sockets' rows alive and drop rows left behind by dead instances."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE community_presence SET seen_at = now() WHERE conn_id = ANY($1::uuid[])", conn_ids
        )
        await conn.execute(
            "DELETE FROM community_presence WHERE seen_at <= now() - make_interval(secs => $1)",
            PRESENCE_TTL_SECONDS,
        )


async def presence_list() -> list[tuple[str, Optional[str]]]:
    """(handle, channel being viewed) for every open socket on any instance."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT handle, channel_id FROM community_presence WHERE seen_at > now() - make_interval(secs => $1)",
            PRESENCE_TTL_SECONDS,
        )
    return [(r["handle"], r["channel_id"]) for r in rows]


# --- community aliases, mentions, images, expiry ---

async def get_alias(user_id: UUID) -> Optional[str]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval("SELECT community_alias FROM users WHERE id = $1", user_id)


async def alias_owner(alias: str) -> Optional[UUID]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "SELECT id FROM users WHERE lower(community_alias) = lower($1)", alias
        )


async def set_alias(user_id: UUID, alias: str) -> None:
    """Raises asyncpg.UniqueViolationError if another person has it."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE users SET community_alias = $2 WHERE id = $1", user_id, alias)


async def users_for_aliases(aliases: list[str]) -> dict[str, UUID]:
    """Map lower-cased aliases to user ids, for the ones that exist."""
    if not aliases:
        return {}
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, lower(community_alias) AS alias FROM users WHERE lower(community_alias) = ANY($1::text[])",
            [a.lower() for a in aliases],
        )
    return {r["alias"]: r["id"] for r in rows}


async def search_aliases(prefix: str, limit: int = 8) -> list[str]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT community_alias FROM users
            WHERE community_alias IS NOT NULL AND lower(community_alias) LIKE lower($1) || '%'
            ORDER BY lower(community_alias) LIMIT $2
            """,
            prefix,
            limit,
        )
    return [r["community_alias"] for r in rows]


async def insert_image(data: bytes, mime: str, width: int, height: int) -> UUID:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "INSERT INTO community_images (data, mime, width, height) VALUES ($1, $2, $3, $4) RETURNING id",
            data, mime, width, height,
        )


async def get_image(image_id: UUID) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT data, mime FROM community_images
            WHERE id = $1 AND created_at > now() - make_interval(hours => $2)
              AND NOT EXISTS (
                  SELECT 1 FROM community_messages m WHERE m.image_id = $1 AND m.hidden_at IS NOT NULL
              )
            """,
            image_id,
            COMMUNITY_TTL_HOURS,
        )
    return dict(row) if row else None


async def purge_expired_community() -> tuple[int, int]:
    """Delete community messages and images older than the TTL. Returns (messages, images)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            m = await conn.execute(
                "DELETE FROM community_messages WHERE created_at <= now() - make_interval(hours => $1)",
                COMMUNITY_TTL_HOURS,
            )
            i = await conn.execute(
                "DELETE FROM community_images WHERE created_at <= now() - make_interval(hours => $1)",
                COMMUNITY_TTL_HOURS,
            )
    return int(m.split()[-1]), int(i.split()[-1])


# --- profile ---

async def update_profile(
    user_id: UUID, preferred_name: Optional[str], language: str, interests: list[str]
) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE users
               SET preferred_name = $2, language = $3, interests = $4,
                   onboarded_at = COALESCE(onboarded_at, now())
             WHERE id = $1
            """,
            user_id, preferred_name, language, interests,
        )


async def set_email(user_id: UUID, email: str) -> None:
    """Raises asyncpg.UniqueViolationError if another account has it."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE users SET email = $2 WHERE id = $1", user_id, email)


async def users_needing_setup_reminder() -> list[dict]:
    """Accounts with an email that haven't finished their profile and weren't reminded yet."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, username, email FROM users
            WHERE email IS NOT NULL AND onboarded_at IS NULL AND setup_reminder_sent_at IS NULL
            """
        )
    return [dict(r) for r in rows]


async def mark_setup_reminder_sent(user_id: UUID) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE users SET setup_reminder_sent_at = now() WHERE id = $1", user_id)


# --- event reminders ---

async def events_due_for_reminder(start: date, end: date) -> list[dict]:
    """Un-reminded events dated between start and end (inclusive) for people with an email."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT e.id, COALESCE(e.event_title, e.segment_text) AS segment_text, e.event_date, e.event_time, e.person,
                   u.id AS user_id, u.username, u.preferred_name, u.email
            FROM entries e JOIN users u ON u.id = e.user_id
            WHERE COALESCE(e.corrected_type, e.entry_type) = 'event'
              AND e.event_date BETWEEN $1 AND $2
              AND e.reminder_sent_at IS NULL
              AND NOT e.is_fallback
              AND NOT e.event_dismissed
              AND u.email IS NOT NULL
            """,
            start,
            end,
        )
    return [dict(r) for r in rows]


async def claim_reminder(entry_id: UUID) -> bool:
    """Mark a reminder as sent; False if another run already did."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return bool(
            await conn.fetchval(
                "UPDATE entries SET reminder_sent_at = now() WHERE id = $1 AND reminder_sent_at IS NULL RETURNING TRUE",
                entry_id,
            )
        )


async def release_reminder(entry_id: UUID) -> None:
    """Undo claim_reminder after a failed send."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE entries SET reminder_sent_at = NULL WHERE id = $1", entry_id)


# --- daily summaries ---

async def get_day_summary(user_id: UUID, day: date) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM day_summaries WHERE user_id = $1 AND day = $2", user_id, day
        )
    return dict(row) if row else None


async def save_day_summary(user_id: UUID, day: date, data: dict, entry_count: int) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO day_summaries (user_id, day, title, body, mood, highlights, looking_ahead, entry_count)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            ON CONFLICT (user_id, day) DO UPDATE
               SET title = EXCLUDED.title, body = EXCLUDED.body, mood = EXCLUDED.mood,
                   highlights = EXCLUDED.highlights, looking_ahead = EXCLUDED.looking_ahead,
                   entry_count = EXCLUDED.entry_count, updated_at = now()
            RETURNING *
            """,
            user_id, day, data["title"], data["body"], data.get("mood"),
            data.get("highlights", []), data.get("looking_ahead", []), entry_count,
        )
    return dict(row)


async def days_with_entries(user_id: UUID, limit: int = 60) -> list[date]:
    """Most recent days the person wrote anything, newest first."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT DISTINCT {_DAY} AS day FROM messages
            WHERE user_id = $1 AND role = 'user' AND kind <> 'action'
            ORDER BY day DESC LIMIT $2
            """,
            user_id, limit,
        )
    return [r["day"] for r in rows]


async def day_pages(user_id: UUID) -> list[dict]:
    """Every diary page written so far, oldest first."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT * FROM day_summaries WHERE user_id = $1 ORDER BY day", user_id)
    return [dict(r) for r in rows]


# --- reminders people add, edit and remove ---

async def add_reminder(
    user_id: UUID, title: str, event_date: date, event_time: Optional[time], message_id: Optional[UUID]
) -> EntryOut:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO entries (user_id, raw_text, segment_text, event_title, entry_type, sentiment,
                                 event_date, event_time, user_confirmed, message_id)
            VALUES ($1, $2, $2, $2, 'event', 'neutral', $3, $4, 1, $5)
            RETURNING *
            """,
            user_id, title, event_date, event_time, message_id,
        )
    return EntryOut.model_validate(dict(row))


async def get_event(user_id: UUID, entry_id: UUID) -> Optional[EntryOut]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT * FROM entries WHERE id = $2 AND user_id = $1 AND NOT event_dismissed
               AND COALESCE(corrected_type, entry_type) = 'event' AND event_date IS NOT NULL
            """,
            user_id, entry_id,
        )
    return EntryOut.model_validate(dict(row)) if row else None


async def edit_event(
    user_id: UUID, entry_id: UUID, title: str, event_date: date, event_time: Optional[time]
) -> Optional[EntryOut]:
    """Change a reminder. A new day or time earns a new reminder email."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            UPDATE entries
               SET event_title = $3, event_date = $4, event_time = $5,
                   reminder_sent_at = CASE
                       WHEN event_date IS DISTINCT FROM $4 OR event_time IS DISTINCT FROM $5 THEN NULL
                       ELSE reminder_sent_at END
             WHERE id = $2 AND user_id = $1
            RETURNING *
            """,
            user_id, entry_id, title, event_date, event_time,
        )
    return EntryOut.model_validate(dict(row)) if row else None


async def dismiss_event(user_id: UUID, entry_id: UUID) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE entries SET event_dismissed = TRUE, calendar_synced_at = NULL WHERE id = $2 AND user_id = $1",
            user_id, entry_id,
        )


async def set_calendar_synced(entry_id: UUID, synced: bool, link: Optional[str] = None) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE entries SET calendar_synced_at = CASE WHEN $2 THEN now() END, calendar_link = $3 WHERE id = $1",
            entry_id, synced, link,
        )


# --- live talk: what is waiting for an answer, or was just saved ---

PENDING_MINUTES = 10


async def get_pending(user_id: UUID) -> Optional[str]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "SELECT payload FROM pending_actions WHERE user_id = $1 AND created_at > now() - make_interval(mins => $2)",
            user_id, PENDING_MINUTES,
        )


async def set_pending(user_id: UUID, payload: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO pending_actions (user_id, payload) VALUES ($1, $2)
            ON CONFLICT (user_id) DO UPDATE SET payload = EXCLUDED.payload, created_at = now()
            """,
            user_id, payload,
        )


async def take_pending(user_id: UUID) -> Optional[str]:
    """Remove and return the waiting reminder, so a yes can only ever save it once."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval(
            """
            WITH gone AS (DELETE FROM pending_actions WHERE user_id = $1 RETURNING payload, created_at)
            SELECT payload FROM gone WHERE created_at > now() - make_interval(mins => $2)
            """,
            user_id, PENDING_MINUTES,
        )


# --- places ---

async def add_place(user_id: UUID, place: dict) -> PlaceOut:
    """Saving the same map place again updates it instead of adding a second pin."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO places (user_id, name, area, lat, lon, osm_ref, list_name, note, mood)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ON CONFLICT (user_id, osm_ref) DO UPDATE
               SET list_name = EXCLUDED.list_name, note = EXCLUDED.note, mood = EXCLUDED.mood
            RETURNING *
            """,
            user_id, place["name"], place["area"], place["lat"], place["lon"], place["osm_ref"],
            place["list_name"], place["note"], place["mood"],
        )
    return PlaceOut.model_validate(dict(row))


async def fetch_places(user_id: UUID) -> list[PlaceOut]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT * FROM places WHERE user_id = $1 ORDER BY created_at DESC", user_id)
    return [PlaceOut.model_validate(dict(r)) for r in rows]


async def delete_place(user_id: UUID, place_id: UUID) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "DELETE FROM places WHERE user_id = $1 AND id = $2 RETURNING TRUE", user_id, place_id
        ) is True


# --- Google ---

async def start_google_flow(
    token_hash: str, browser_hash: str, purpose: str, user_id: Optional[UUID], code_verifier: Optional[str]
) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM google_flows WHERE created_at < now() - interval '1 hour'")
        await conn.execute(
            """
            INSERT INTO google_flows (token_hash, browser_hash, purpose, user_id, code_verifier)
            VALUES ($1, $2, $3, $4, $5)
            """,
            token_hash, browser_hash, purpose, user_id, code_verifier,
        )


async def take_google_flow(token_hash: str, browser_hash: str, max_age_seconds: int) -> Optional[dict]:
    """Use up a flow token. None if unknown, expired or from another browser."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            DELETE FROM google_flows WHERE token_hash = $1 AND browser_hash = $2
            RETURNING purpose, user_id, code_verifier, created_at > now() - make_interval(secs => $3) AS fresh
            """,
            token_hash, browser_hash, float(max_age_seconds),
        )
    return dict(row) if row and row["fresh"] else None


async def fetch_user(user_id: UUID) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM users WHERE id = $1", user_id)
    return dict(row) if row else None


async def user_id_for_google(google_sub: str) -> Optional[UUID]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval("SELECT user_id FROM google_identities WHERE google_sub = $1", google_sub)


async def link_google(google_sub: str, user_id: UUID) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO google_identities (google_sub, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            google_sub, user_id,
        )


async def create_google_user(
    username: str, password_hash: str, email: str, name: Optional[str], google_sub: str
) -> UUID:
    """New account plus its Google identity. Raises UniqueViolationError on a taken username or email."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            user_id = await conn.fetchval(
                "INSERT INTO users (username, password_hash, email, preferred_name) VALUES ($1, $2, $3, $4) RETURNING id",
                username, password_hash, email, name,
            )
            await conn.execute(
                "INSERT INTO google_identities (google_sub, user_id) VALUES ($1, $2)", google_sub, user_id
            )
    return user_id


async def get_google_connection(user_id: UUID) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM google_connections WHERE user_id = $1", user_id)
    return dict(row) if row else None


async def save_google_connection(
    user_id: UUID, google_sub: str, google_email: str, refresh_token: str, scopes: list[str]
) -> None:
    """Store a new grant. Calendar and file ids are kept only if it's the same Google account."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            previous = await conn.fetchval(
                "SELECT google_sub FROM google_connections WHERE user_id = $1 FOR UPDATE", user_id
            )
            if previous is not None and previous != google_sub:
                await conn.execute("DELETE FROM google_connections WHERE user_id = $1", user_id)
                await conn.execute("UPDATE entries SET calendar_synced_at = NULL WHERE user_id = $1", user_id)
            await conn.execute(
                """
                INSERT INTO google_connections (user_id, google_sub, google_email, refresh_token, scopes)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (user_id) DO UPDATE
                   SET google_email = EXCLUDED.google_email, refresh_token = EXCLUDED.refresh_token,
                       scopes = EXCLUDED.scopes
                """,
                user_id, google_sub, google_email, refresh_token, scopes,
            )


_GOOGLE_FIELDS = {"refresh_token", "calendar_id", "diary_file_id", "routines", "backup_every"}


async def update_google_connection(user_id: UUID, field: str, value: Optional[str]) -> None:
    if field not in _GOOGLE_FIELDS:
        raise ValueError(field)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(f"UPDATE google_connections SET {field} = $2 WHERE user_id = $1", user_id, value)


async def delete_google_connection(user_id: UUID) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("DELETE FROM google_connections WHERE user_id = $1", user_id)
            await conn.execute("UPDATE entries SET calendar_synced_at = NULL WHERE user_id = $1", user_id)


# --- diary backups ---

async def days_needing_page(user_id: UUID, limit: int) -> list[date]:
    """Days with no diary page, or with entries newer than their page. Newest first."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT m.day FROM (
                SELECT {_DAY} AS day, COUNT(*) AS n FROM messages
                WHERE user_id = $1 AND role = 'user' AND kind <> 'action' GROUP BY 1
            ) m LEFT JOIN day_summaries s ON s.user_id = $1 AND s.day = m.day
            WHERE s.day IS NULL OR s.entry_count <> m.n
            ORDER BY m.day DESC LIMIT $2
            """,
            user_id, limit,
        )
    return [r["day"] for r in rows]


async def claim_due_backups(limit: int) -> list[UUID]:
    """Take backups whose time has come. One that failed or was cut off is due again after an hour."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            UPDATE google_connections SET backup_tried_at = now()
             WHERE user_id IN (
                SELECT user_id FROM google_connections
                 WHERE backup_every IS NOT NULL AND refresh_token IS NOT NULL
                   AND (backup_last_at IS NULL OR backup_last_at <= now() - CASE backup_every
                        WHEN 'daily' THEN interval '1 day'
                        WHEN 'weekly' THEN interval '7 days'
                        ELSE interval '1 month' END)
                   AND (backup_tried_at IS NULL OR backup_tried_at < now() - interval '1 hour')
                 ORDER BY backup_last_at NULLS FIRST
                 LIMIT $1 FOR UPDATE SKIP LOCKED
             )
            RETURNING user_id
            """,
            limit,
        )
    return [r["user_id"] for r in rows]


async def backup_finished(user_id: UUID, problem: Optional[str]) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE google_connections
               SET backup_problem = $2,
                   backup_last_at = CASE WHEN $2::text IS NULL THEN now() ELSE backup_last_at END
             WHERE user_id = $1
            """,
            user_id, problem,
        )


# --- asking before friends are emailed ---

async def open_friend_ask(user_id: UUID) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO friend_asks (user_id) VALUES ($1) ON CONFLICT (user_id) DO UPDATE SET created_at = now()",
            user_id,
        )


async def friend_ask_open(user_id: UUID, hours: int) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return bool(await conn.fetchval(
            "SELECT TRUE FROM friend_asks WHERE user_id = $1 AND created_at > now() - make_interval(hours => $2)",
            user_id, hours,
        ))


async def take_friend_ask(user_id: UUID, hours: int) -> bool:
    """Close the question; True if it was still open. Only one caller can get True."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return bool(await conn.fetchval(
            "DELETE FROM friend_asks WHERE user_id = $1 RETURNING created_at > now() - make_interval(hours => $2)",
            user_id, hours,
        ))


# --- learning from corrections ---

async def recent_corrections(user_id: UUID, limit: int = 200) -> list[dict]:
    """Lines whose reading the person changed, newest first, with the reading they chose."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT segment_text, COALESCE(corrected_type, entry_type) AS type,
                   COALESCE(corrected_sentiment, sentiment) AS sentiment
            FROM entries
            WHERE user_id = $1
              AND (corrected_type <> entry_type OR corrected_sentiment <> sentiment)
            ORDER BY created_at DESC LIMIT $2
            """,
            user_id, limit,
        )
    return [dict(r) for r in rows]


# --- topics and follow-ups ---

async def entries_since(user_id: UUID, start: date) -> list[dict]:
    """Every moment since a day, with the effective reading."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT id, raw_text, segment_text, topic, {_DAY} AS day, message_id, is_fallback,
                   COALESCE(corrected_type, entry_type) AS type,
                   COALESCE(corrected_sentiment, sentiment) AS sentiment
            FROM entries
            WHERE user_id = $1 AND {_DAY} >= $2::date
            ORDER BY created_at
            """,
            user_id, start,
        )
    return [dict(r) for r in rows]


# How they felt about the event when they mentioned it: the event's own reading or,
# when that is neutral, the strongest feeling in the same message.
_FELT_BEFORE = """
    COALESCE(
        NULLIF(COALESCE(e.corrected_sentiment, e.sentiment), 'neutral'),
        (SELECT COALESCE(o.corrected_sentiment, o.sentiment) FROM entries o
          WHERE o.message_id = e.message_id AND o.user_id = e.user_id
            AND COALESCE(o.corrected_sentiment, o.sentiment) <> 'neutral'
          ORDER BY COALESCE(o.corrected_sentiment, o.sentiment) = 'negative' DESC LIMIT 1),
        'neutral')
"""


async def events_to_follow_up(user_id: UUID, start: date, end: date) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT e.id, COALESCE(e.event_title, e.segment_text) AS title, e.raw_text, e.event_date, e.event_time, e.created_at
            FROM entries e
            WHERE e.user_id = $1 AND COALESCE(e.corrected_type, e.entry_type) = 'event'
              AND e.event_date BETWEEN $2 AND $3
              AND e.followed_up_at IS NULL AND NOT e.event_dismissed AND NOT e.is_fallback
            ORDER BY e.event_date DESC, e.event_time DESC NULLS LAST
            """,
            user_id, start, end,
        )
    return [dict(r) for r in rows]


async def answer_follow_up(user_id: UUID, entry_id: UUID, felt: Optional[str]) -> Optional[dict]:
    """Record how it went. None if there is no such unanswered event of theirs."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"""
            UPDATE entries e SET followed_up_at = now(), felt_after = $3
            WHERE e.id = $2 AND e.user_id = $1 AND e.followed_up_at IS NULL
              AND e.event_date IS NOT NULL AND e.event_date <= {_TODAY}
            RETURNING {_FELT_BEFORE} AS before, felt_after AS after
            """,
            user_id, entry_id, felt,
        )
    return dict(row) if row else None


async def follow_ups_since(user_id: UUID, start: date) -> list[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT COALESCE(e.event_title, e.segment_text) AS title, e.event_date,
                   {_FELT_BEFORE} AS before, e.felt_after AS after
            FROM entries e
            WHERE e.user_id = $1 AND e.felt_after IS NOT NULL AND e.event_date >= $2
            ORDER BY e.event_date DESC
            """,
            user_id, start,
        )
    return [dict(r) for r in rows]


# --- community moderation ---

async def reports_made_today(user_id: UUID) -> int:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval(
            "SELECT COUNT(*) FROM community_reports WHERE reporter_id = $1 AND created_at > now() - interval '1 day'",
            user_id,
        )


async def report_message(message_id: UUID, reporter_id: UUID, reason: str, hide_after: int) -> bool:
    """Save a report. True if this one hid the message for everyone.

    "worried" is concern for the writer, so it never counts towards hiding.
    A message a moderator chose to keep is not hidden again.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            # Locked, so two reports at once can't both miss the limit.
            await conn.execute("SELECT 1 FROM community_messages WHERE id = $1 FOR UPDATE", message_id)
            await conn.execute(
                """
                INSERT INTO community_reports (message_id, reporter_id, reason) VALUES ($1, $2, $3)
                ON CONFLICT (message_id, reporter_id) DO UPDATE SET reason = EXCLUDED.reason
                """,
                message_id, reporter_id, reason,
            )
            return bool(await conn.fetchval(
                """
                UPDATE community_messages SET hidden_at = now()
                WHERE id = $1 AND hidden_at IS NULL AND reviewed_at IS NULL
                  AND (SELECT COUNT(*) FROM community_reports
                        WHERE message_id = $1 AND reason <> 'worried') >= $2
                RETURNING TRUE
                """,
                message_id, hide_after,
            ))


async def reported_messages() -> list[dict]:
    """Messages waiting for a moderator, most reported first. Never says who reported."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT m.id, m.handle, m.content, m.image_id, m.created_at, m.hidden_at IS NOT NULL AS hidden,
                   c.name AS channel, array_agg(r.reason ORDER BY r.created_at) AS reasons
            FROM community_messages m
            JOIN community_reports r ON r.message_id = m.id
            LEFT JOIN community_channels c ON c.id = m.channel_id
            WHERE m.reviewed_at IS NULL AND m.created_at > now() - make_interval(hours => $1)
            GROUP BY m.id, c.name
            ORDER BY COUNT(*) DESC, m.created_at
            """,
            COMMUNITY_TTL_HOURS,
        )
    return [dict(r) for r in rows]


async def review_message(message_id: UUID, keep: bool) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return bool(await conn.fetchval(
            """
            UPDATE community_messages
            SET reviewed_at = now(), hidden_at = CASE WHEN $2 THEN NULL ELSE COALESCE(hidden_at, now()) END
            WHERE id = $1 RETURNING TRUE
            """,
            message_id, keep,
        ))


# --- safety plan and weekly reflection ---

async def get_safety_plan(user_id: UUID) -> Optional[str]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval("SELECT plan FROM safety_plans WHERE user_id = $1", user_id)


async def save_safety_plan(user_id: UUID, plan: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO safety_plans (user_id, plan) VALUES ($1, $2)
            ON CONFLICT (user_id) DO UPDATE SET plan = EXCLUDED.plan, updated_at = now()
            """,
            user_id, plan,
        )


async def get_week_reflection(user_id: UUID, fingerprint: str) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT summary, wins FROM week_reflections WHERE user_id = $1 AND fingerprint = $2", user_id, fingerprint
        )
    return dict(row) if row else None


async def save_week_reflection(user_id: UUID, fingerprint: str, summary: str, wins: list[str]) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO week_reflections (user_id, fingerprint, summary, wins) VALUES ($1, $2, $3, $4)
            ON CONFLICT (user_id) DO UPDATE
            SET fingerprint = EXCLUDED.fingerprint, summary = EXCLUDED.summary, wins = EXCLUDED.wins
            """,
            user_id, fingerprint, summary, wins,
        )
