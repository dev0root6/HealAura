"""Real-time fan-out for the community, plus alias and @mention rules.

Every open Community tab holds one WebSocket here. New messages (from people
and from companions), who-is-typing hints and the online count are pushed to
all of them, so the channel works as a live chat room.

The API may run as several instances (Vercel adds and removes them with traffic),
so events travel through Postgres LISTEN/NOTIFY and each instance passes them to
its own sockets. Who's online lives in the community_presence table. The listening
connection is only open while someone is connected here.
"""

import asyncio
import json
import logging
import re
from collections.abc import Callable
from uuid import UUID, uuid4

import asyncpg
from fastapi import WebSocket

import db

logger = logging.getLogger(__name__)

_PG_CHANNEL = "healaura_community"
_BEAT_SECONDS = 20  # well under db.PRESENCE_TTL_SECONDS

# The AI's name in the community; nobody else can take it.
AI_ALIAS = "HealAura"
RESERVED_ALIASES = {
    "healaura", "heal_aura", "admin", "admins", "moderator", "mod", "mods", "system",
    "everyone", "here", "channel", "ai", "bot", "support", "staff", "you",
}
ALIAS_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,19}$")
MENTION_RE = re.compile(r"@([A-Za-z][A-Za-z0-9_]{2,19})\b")


def alias_problem(alias: str) -> str | None:
    """Why an alias can't be used, or None if it's fine (availability checked separately)."""
    if not ALIAS_RE.match(alias):
        return "3–20 characters: letters, numbers or _, starting with a letter."
    if alias.lower() in RESERVED_ALIASES or alias.lower().startswith("healaura"):
        return "That name is reserved."
    return None


def mentions(text: str) -> list[str]:
    """Distinct @aliases in a message, in order."""
    seen: dict[str, str] = {}
    for m in MENTION_RE.finditer(text or ""):
        seen.setdefault(m.group(1).lower(), m.group(1))
    return list(seen.values())


class Hub:
    """This instance's open sockets, joined to every other instance through Postgres."""

    def __init__(self) -> None:
        # socket -> {"id", "handle", "user", "channel"}
        self._clients: dict[WebSocket, dict] = {}
        self._lock = asyncio.Lock()  # guards starting/stopping the listener
        self._listener: asyncpg.Connection | None = None
        self._inbox: asyncio.Queue[str] = asyncio.Queue()
        self._tasks: list[asyncio.Task] = []
        self._last_presence: dict | None = None

    # --- sockets ---

    async def join(self, ws: WebSocket, handle: str, user_id: UUID) -> None:
        info = {"id": uuid4(), "handle": handle, "user": user_id, "channel": None}
        async with self._lock:
            self._clients[ws] = info
            await self._start()
        await self._save_presence(info)

    def handle_of(self, ws: WebSocket) -> str | None:
        info = self._clients.get(ws)
        return info["handle"] if info else None

    async def view(self, ws: WebSocket, channel_id: str) -> None:
        info = self._clients.get(ws)
        if info:
            info["channel"] = channel_id
            await self._save_presence(info)

    async def leave(self, ws: WebSocket) -> None:
        async with self._lock:
            info = self._clients.pop(ws, None)
            if not self._clients:
                await self._stop()
        if info:
            try:
                await db.presence_remove(info["id"])
            except Exception:  # the row expires by itself
                logger.exception("Could not clear community presence")
            await self._publish({"kind": "presence"})

    async def _save_presence(self, info: dict) -> None:
        try:
            await db.presence_set(info["id"], info["user"], info["handle"], info["channel"])
        except Exception:
            logger.exception("Could not save community presence")
        await self._publish({"kind": "presence"})

    # --- sending (to people on every instance) ---

    async def rename(self, user_id: UUID, handle: str) -> None:
        """A person changed their alias: update their open sockets."""
        await db.presence_rename(user_id, handle)
        await self._publish({"kind": "rename", "user": str(user_id), "handle": handle})

    async def send_to_users(self, user_ids: set[UUID], event: dict) -> None:
        """Deliver an event only to these people's open tabs (e.g. a mention)."""
        await self._publish({"kind": "event", "event": event, "users": [str(u) for u in user_ids]})

    async def broadcast(
        self, event: dict, *, exclude: WebSocket | None = None, channel: str | None = None
    ) -> None:
        """Send to everyone, or only to sockets viewing `channel`."""
        skip = self._clients.get(exclude) if exclude else None
        await self._publish(
            {"kind": "event", "event": event, "channel": channel, "exclude": str(skip["id"]) if skip else None}
        )

    async def _publish(self, envelope: dict) -> None:
        # ensure_ascii=False keeps Tamil/Hindi text well inside NOTIFY's 8000-byte limit.
        payload = json.dumps(envelope, default=str, ensure_ascii=False)
        try:
            await db.notify(_PG_CHANNEL, payload)
            if self._listening():
                return  # it comes back to us through LISTEN
        except Exception:
            logger.exception("Could not publish a community event to other instances")
        self._inbox.put_nowait(payload)  # at least reach the people connected here

    # --- receiving ---

    def _listening(self) -> bool:
        return self._listener is not None and not self._listener.is_closed()

    async def _listen(self) -> None:
        conn = await db.listen_connection()
        await conn.add_listener(_PG_CHANNEL, lambda _c, _pid, _ch, payload: self._inbox.put_nowait(payload))
        self._listener = conn

    async def _start(self) -> None:
        if self._tasks:
            return
        self._inbox = asyncio.Queue()
        self._last_presence = None
        try:
            await self._listen()
        except Exception:
            logger.exception("Community listener could not start; will retry")
        self._tasks = [asyncio.create_task(self._deliver_forever()), asyncio.create_task(self._beat_forever())]

    async def _stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        self._tasks = []
        listener, self._listener = self._listener, None
        if listener is not None and not listener.is_closed():
            try:
                await listener.close(timeout=5)
            except Exception:
                logger.warning("Community listener did not close cleanly")

    async def _deliver_forever(self) -> None:
        while True:
            payload = await self._inbox.get()
            try:
                await self._deliver(json.loads(payload))
            except Exception:
                logger.exception("Could not deliver a community event")

    async def _deliver(self, env: dict) -> None:
        if env["kind"] == "presence":
            await self._send_presence()
        elif env["kind"] == "rename":
            for info in self._clients.values():
                if str(info["user"]) == env["user"]:
                    info["handle"] = env["handle"]
            await self._send_presence()
        else:
            users, channel, exclude = env.get("users"), env.get("channel"), env.get("exclude")
            await self._send(
                env["event"],
                lambda c: (users is None or str(c["user"]) in users)
                and (channel is None or c["channel"] == channel)
                and str(c["id"]) != exclude,
            )

    async def _send_presence(self, only_if_changed: bool = False) -> None:
        """Distinct people online overall, and per channel they're viewing."""
        rows = await db.presence_list()
        per: dict[str, set[str]] = {}
        for handle, channel in rows:
            if channel:
                per.setdefault(channel, set()).add(handle)
        # The same person in two tabs counts once.
        now = {"online": len({h for h, _ in rows}), "channels": {k: len(v) for k, v in per.items()}}
        if only_if_changed and now == self._last_presence:
            return
        self._last_presence = now
        await self._send({"type": "presence", **now}, lambda _c: True)

    async def _send(self, event: dict, wanted: Callable[[dict], bool]) -> None:
        data = json.dumps(event, default=str)
        for ws, info in list(self._clients.items()):
            if wanted(info):
                try:
                    await ws.send_text(data)
                except Exception:  # closed mid-send; its own handler calls leave()
                    pass

    async def _beat_forever(self) -> None:
        while True:
            await asyncio.sleep(_BEAT_SECONDS)
            try:
                await db.presence_refresh([c["id"] for c in self._clients.values()])
                await self._send_presence(only_if_changed=True)
                if not self._listening():
                    await self._listen()
                    # Events may have been missed: have tabs reconnect, which reloads their channel.
                    for ws in list(self._clients):
                        try:
                            await ws.close(code=1012, reason="Resync")
                        except Exception:
                            pass
            except Exception:
                logger.exception("Community heartbeat failed")


hub = Hub()
