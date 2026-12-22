"""Live Talk: one spoken turn in, an answer out, and sometimes something done.

Crisis checks run on every turn. If a turn hints at self-harm it is always
handled as a normal conversation turn, with the helpline card and friend alerts,
whatever action it might also have contained.
"""

import asyncio
import json
import logging
from datetime import date, datetime, time, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel

import auth
import db
import google_client
import live_agent
import place_finder
import safety
import scheduler
import trends
from live_agent import Decision, say, when
from models import LiveAction, LiveResponse, UserOut
from routes.entries import finish_entry, hear, think

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/entries/live", tags=["live talk"])


class AnswerIn(BaseModel):
    save: bool


def _now() -> datetime:
    return datetime.now(scheduler.TZ)


@router.post("", response_model=LiveResponse)
async def live_turn(
    file: UploadFile = File(...),
    mode: Literal["short", "long"] = Form("short"),
    user: UserOut = Depends(auth.get_current_user),
) -> LiveResponse:
    text, detected = await hear(file, live=True)
    lang = live_agent.language_for(text, detected, user.language)

    async def conversation(thinking=None, crisis: bool = False) -> LiveResponse:
        thought = await (thinking or think(user, text, mode))
        done = await finish_entry(user, text, thought, language_code=detected, crisis=crisis)
        return LiveResponse(entries=done.entries, reply=done.reply, transcript=text)

    if safety.matches_crisis_phrase(text):
        await db.take_pending(user.id)  # a later "yes" must not be taken as an answer to it
        return await conversation()

    stored = await db.get_pending(user.id)
    pending = json.loads(stored) if stored else None
    answer = live_agent.yes_or_no(text) if pending else None
    if answer is not None and (not answer or _complete(pending)):
        return await _answer(user, answer, lang, text)

    # Work out the reply at the same time, so ordinary conversation isn't slower.
    thinking = asyncio.create_task(think(user, text, mode))
    try:
        decision = await live_agent.decide(text, pending, _now())
        if decision.action == "chat" or decision.crisis:
            if pending:
                await db.take_pending(user.id)
            return await conversation(thinking, crisis=decision.crisis)
        if decision.action == "add_reminder" and decision.shared_more:
            return await _propose(user, decision, pending, lang, text, detected, await thinking)
        if decision.action == "add_reminder":
            return await _propose(user, decision, pending, lang, text, detected)
        if decision.action == "save_place":
            thought = await thinking if decision.shared_more else None
            return await _propose_place(user, decision, pending, lang, text, detected, thought)
        if decision.action in ("confirm", "cancel"):
            return await _answer(user, decision.action == "confirm", lang, text)
        if pending:
            await db.take_pending(user.id)
        if decision.action == "upcoming":
            return await _upcoming(user, lang, text)
        reply, counts = live_agent.week_mood(await trends.build(user.id, 7), lang)
        return await _respond(user, lang, text, reply, LiveAction(kind="mood", counts=counts))
    finally:
        if not thinking.done():
            thinking.cancel()
        # Collect the result either way, so an unused failure isn't logged as a stray error.
        await asyncio.gather(thinking, return_exceptions=True)


@router.post("/answer", response_model=LiveResponse)
async def answer_with_button(payload: AnswerIn, user: UserOut = Depends(auth.get_current_user)) -> LiveResponse:
    """The Save and Cancel buttons on the card: the same as saying yes or no."""
    stored = await db.get_pending(user.id)
    lang = (json.loads(stored).get("lang") if stored else None) or live_agent.language_for("", None, user.language)
    return await _answer(user, payload.save, lang, None)


def _complete(pending: dict) -> bool:
    """Whether a yes is enough to save it."""
    return bool(pending["name"] if pending.get("kind") == "place" else pending["date"])


async def _respond(
    user: UserOut, lang: str, text: Optional[str], reply: str, action: LiveAction, *, entries=(), message_id=None
) -> LiveResponse:
    """Store an action turn in today's conversation. 'action' turns stay out of the diary."""
    code = live_agent.SPEECH_LANGUAGE[lang]
    if text is not None and message_id is None:
        await db.insert_message(user.id, "user", text, kind="action", language_code=code)
    message = await db.insert_message(user.id, "assistant", reply, kind="action", language_code=code)
    return LiveResponse(entries=list(entries), reply=message, transcript=text or "", action=action)


async def _propose(
    user: UserOut, decision: Decision, pending: Optional[dict], lang: str, text: str,
    detected: Optional[str], thought=None,
) -> LiveResponse:
    """Read the reminder back and wait for a yes."""
    before = pending if pending and pending.get("kind") != "place" else {}
    title = decision.title or before.get("title") or "Reminder"
    day = decision.day or (date.fromisoformat(before["date"]) if before.get("date") else None)
    at = decision.at or (time.fromisoformat(before["time"]) if before.get("time") else None)
    now = _now()
    if day is None:
        question = say("ask_day", lang, title=title)
    elif day < now.date() or (day == now.date() and at and at <= now.time()):
        question, day, at = say("past", lang), None, None
    else:
        question = say("ask", lang, title=title, when=when(day, at, lang, now.date()))
    await db.set_pending(user.id, json.dumps({
        "title": title, "date": day.isoformat() if day else None,
        "time": at.strftime("%H:%M") if at else None, "lang": lang,
    }, ensure_ascii=False))
    action = LiveAction(
        kind="confirm" if day else "ask", title=title, event_date=day, event_time=at,
        when=when(day, at, lang, now.date()) if day else None,
    )
    if thought is None:
        return await _respond(user, lang, text, question, action)

    # They also talked about their day: keep that in the journal and answer it too.
    # The event itself is left out, since it's saved only after a yes.
    done = await finish_entry(user, text, thought, language_code=detected, events=False)
    if done.reply.crisis:
        await db.take_pending(user.id)
        return LiveResponse(entries=done.entries, reply=done.reply, transcript=text)
    asked = await _respond(user, lang, text, question, action, entries=done.entries, message_id=done.reply.id)
    return _joined(asked, done.reply, question)


def _joined(asked: LiveResponse, said, question: str) -> LiveResponse:
    """One spoken reply: the answer to their day, then the question."""
    first = said.content.rstrip()
    if first[-1:].isalnum():
        first += "."  # so the voice pauses before the question
    return asked.model_copy(update={"reply": asked.reply.model_copy(update={
        "id": said.id, "content": f"{first} {question}",
        "needs_support": said.needs_support, "kind": "entry",
    })})


def _place_card(place: dict) -> dict:
    return {"area": place["area"], "list_name": place["list_name"], "on_map": place["lat"] is not None}


async def _propose_place(
    user: UserOut, decision: Decision, pending: Optional[dict], lang: str, text: str,
    detected: Optional[str], thought=None,
) -> LiveResponse:
    """Find the place on the map, read it back with its city and wait for a yes."""
    before = pending if pending and pending.get("kind") == "place" else {}
    name = decision.place or before.get("name")
    found = await place_finder.find(name, decision.area) if name else None
    place = {
        "kind": "place", "lang": lang, "name": name, "area": decision.area,
        "lat": None, "lon": None, "osm_ref": None, **(found or {}),
        "list_name": decision.list_name or before.get("list_name") or "Best places",
        # Their first words about it, not a later "no, the one in Goa".
        "note": before.get("note") or text[:500], "mood": before.get("mood"),
    }
    if not name:
        question = say("place_name", lang)
    elif found:
        question = say("place_ask", lang, title=place["name"], where=place["area"] or "", list=place["list_name"])
    else:
        question = say("place_missing", lang, title=name)

    done = None
    if thought is not None:  # they also told us about the visit: that belongs in the journal
        done = await finish_entry(user, text, thought, language_code=detected, events=False)
        if done.reply.crisis:
            await db.take_pending(user.id)
            return LiveResponse(entries=done.entries, reply=done.reply, transcript=text)
        felt = [e.sentiment for e in done.entries if e.sentiment != "neutral"]
        place["mood"] = felt[0] if felt else place["mood"]
    await db.set_pending(user.id, json.dumps(place, ensure_ascii=False))
    action = LiveAction(kind="confirm" if name else "ask", title=name and place["name"], place=_place_card(place))
    if done is None:
        return await _respond(user, lang, text, question, action)
    asked = await _respond(user, lang, text, question, action, entries=done.entries, message_id=done.reply.id)
    return _joined(asked, done.reply, question)


async def _answer(user: UserOut, yes: bool, lang: str, text: Optional[str]) -> LiveResponse:
    stored = await db.take_pending(user.id)
    pending = json.loads(stored) if stored else None
    if not pending or (yes and not _complete(pending)):
        return await _respond(user, lang, text, say("expired", lang), LiveAction(kind="cancelled"))
    if not yes:
        return await _respond(user, lang, text, say("cancelled", lang), LiveAction(kind="cancelled"))
    if pending.get("kind") == "place":
        place = await db.add_place(user.id, pending)
        return await _respond(
            user, lang, text, say("place_saved", lang, title=place.name, list=place.list_name),
            LiveAction(kind="saved", title=place.name, place=_place_card(pending)),
        )
    day = date.fromisoformat(pending["date"])
    at = time.fromisoformat(pending["time"]) if pending["time"] else None
    entry = await db.add_reminder(user.id, pending["title"], day, at, None)
    calendar = await google_client.sync_event(user.id, entry)
    label = when(day, at, lang, _now().date())
    reply = say("saved_calendar" if calendar == "added" else "saved", lang, title=entry.event_title, when=label)
    return await _respond(user, lang, text, reply, LiveAction(
        kind="saved", title=entry.event_title, when=label, event_date=day, event_time=at, calendar=calendar,
    ))


async def _upcoming(user: UserOut, lang: str, text: str) -> LiveResponse:
    today = _now().date()
    ours, theirs = await asyncio.gather(db.fetch_upcoming_events(user.id), google_client.upcoming(user.id))
    items = [
        {"title": e.event_title or e.segment_text, "day": e.event_date, "at": e.event_time}
        for e in ours if e.event_date <= today + timedelta(days=7)
    ]
    seen = {(i["title"].lower(), i["day"]) for i in items}
    items += [t for t in theirs if (t["title"].lower(), t["day"]) not in seen]
    items.sort(key=lambda i: (i["day"], i["at"] is None, i["at"] or time()))
    lines = [{"title": i["title"], "when": when(i["day"], i["at"], lang, today)} for i in items[:5]]
    reply = say("upcoming", lang, items="; ".join(f"{i['title']}, {i['when']}" for i in lines)) if lines else say("none", lang)
    return await _respond(user, lang, text, reply, LiveAction(kind="upcoming", items=lines))
