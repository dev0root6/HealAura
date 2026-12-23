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
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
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
from routes.events import remove_event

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
    just_saved = bool(pending) and pending.get("kind") == "done"
    # A bare "no" after something was saved may answer the conversation, so it never undoes it.
    answer = live_agent.yes_or_no(text) if pending and not just_saved else None
    if answer is not None and (not answer or _complete(pending)):
        return await _answer(user, answer, lang, text)

    # Work out the reply at the same time, so ordinary conversation isn't slower.
    thinking = asyncio.create_task(think(user, text, mode))
    try:
        decision = await live_agent.decide(text, pending, _now())
        if decision.action == "chat" or decision.crisis:
            if pending and not just_saved:
                await db.take_pending(user.id)
            return await conversation(thinking, crisis=decision.crisis)
        if decision.action == "add_reminder":
            thought = await thinking if decision.shared_more else None
            return await _remind(user, decision, pending, lang, text, detected, thought)
        if decision.action == "save_place":
            thought = await thinking if decision.shared_more else None
            return await _propose_place(user, decision, pending, lang, text, detected, thought)
        if decision.action in ("confirm", "cancel"):
            return await _answer(user, decision.action == "confirm", lang, text)
        if pending and not just_saved:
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
    """The Save, Cancel and Undo buttons on the card."""
    stored = await db.get_pending(user.id)
    lang = (json.loads(stored).get("lang") if stored else None) or live_agent.language_for("", None, user.language)
    return await _answer(user, payload.save, lang, None)


def _complete(pending: dict) -> bool:
    """Whether a yes is enough to save it. A waiting reminder still needs its day."""
    return bool(pending.get("kind") == "place" and pending["name"])


async def _respond(
    user: UserOut, lang: str, text: Optional[str], reply: str, action: LiveAction, *, entries=(), message_id=None
) -> LiveResponse:
    """Store an action turn in today's conversation. 'action' turns stay out of the diary."""
    code = live_agent.SPEECH_LANGUAGE[lang]
    if text is not None and message_id is None:
        await db.insert_message(user.id, "user", text, kind="action", language_code=code)
    message = await db.insert_message(user.id, "assistant", reply, kind="action", language_code=code)
    return LiveResponse(entries=list(entries), reply=message, transcript=text or "", action=action)


async def _remind(
    user: UserOut, decision: Decision, pending: Optional[dict], lang: str, text: str,
    detected: Optional[str], thought=None,
) -> LiveResponse:
    """Save the reminder they asked for and read it back, or ask for the day if it's missing."""
    kind = pending.get("kind") if pending else None
    fixing = kind == "done" and decision.changes_last
    before = pending if pending and (fixing or kind is None) else {}
    title = decision.title or before.get("title") or "Reminder"
    day = decision.day or (date.fromisoformat(before["date"]) if before.get("date") else None)
    at = decision.at or (time.fromisoformat(before["time"]) if before.get("time") else None)
    entry_id = UUID(before["entry_id"]) if before.get("entry_id") else None
    now = _now()
    question = None
    if day is None:
        question = say("ask_day", lang, title=title)
    elif day < now.date() or (day == now.date() and at and at <= now.time()):
        question, day, at = say("past", lang), None, None

    done = None
    if thought is not None:
        # They also talked about their day: keep that in the journal and answer it too.
        # The event is left out of it, since it is saved below under its short name.
        done = await finish_entry(user, text, thought, language_code=detected, events=False)
        if done.reply.crisis:
            await db.take_pending(user.id)
            return LiveResponse(entries=done.entries, reply=done.reply, transcript=text)

    if question:
        await db.set_pending(user.id, json.dumps({
            "title": title, "date": None, "time": at.strftime("%H:%M") if at else None, "lang": lang,
            "entry_id": str(entry_id) if entry_id else None,
        }, ensure_ascii=False))
        reply, action = question, LiveAction(kind="ask", title=title)
    else:
        reply, action = await _save_reminder(user, lang, title, day, at, entry_id)
    if done is None:
        return await _respond(user, lang, text, reply, action)
    answered = await _respond(user, lang, text, reply, action, entries=done.entries, message_id=done.reply.id)
    return _joined(answered, done.reply, reply)


async def _save_reminder(
    user: UserOut, lang: str, title: str, day: date, at: Optional[time], entry_id: Optional[UUID]
) -> tuple[str, LiveAction]:
    """Save it here and in Google Calendar. With an entry_id, change that reminder instead."""
    entry = None
    if entry_id and await db.get_event(user.id, entry_id):  # not removed from the list meanwhile
        entry = await db.edit_event(user.id, entry_id, title, day, at)
    if entry is None:
        # Saying the same thing twice shouldn't make two reminders.
        same = [
            e for e in await db.fetch_upcoming_events(user.id)
            if (e.event_title or "").lower() == title.lower() and (e.event_date, e.event_time) == (day, at)
        ]
        entry = same[0] if same else await db.add_reminder(user.id, title, day, at, None)
    calendar = await google_client.sync_event(user.id, entry)
    saved = await db.get_event(user.id, entry.id) or entry
    await db.set_pending(user.id, json.dumps({
        "kind": "done", "entry_id": str(entry.id), "title": title, "date": day.isoformat(),
        "time": at.strftime("%H:%M") if at else None, "lang": lang,
    }, ensure_ascii=False))
    label = when(day, at, lang, _now().date())
    key = {"added": "saved_calendar", "failed": "saved_failed"}.get(calendar, "saved")
    return say(key, lang, title=title, when=label), LiveAction(
        kind="saved", title=title, when=label, event_date=day, event_time=at,
        calendar=calendar, calendar_link=saved.calendar_link, can_undo=True,
    )


async def _undo(user: UserOut, stored: str, pending: dict, lang: str, text: Optional[str]) -> LiveResponse:
    """Take back the reminder that was just saved, here and in Google Calendar."""
    try:
        await remove_event(UUID(pending["entry_id"]), user)
    except HTTPException as exc:
        if exc.status_code != 404:  # Google didn't respond; keep it so they can try again
            await db.set_pending(user.id, stored)
            return await _respond(
                user, lang, text, say("undo_failed", lang, title=pending["title"]),
                LiveAction(kind="saved", title=pending["title"], can_undo=True),
            )
    return await _respond(
        user, lang, text, say("removed", lang, title=pending["title"]), LiveAction(kind="cancelled")
    )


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
    if not yes and pending and pending.get("kind") == "done":
        return await _undo(user, stored, pending, lang, text)
    if not yes:
        key = "cancelled" if pending else "undo_late"
        return await _respond(user, lang, text, say(key, lang), LiveAction(kind="cancelled"))
    if not pending or not _complete(pending):
        return await _respond(user, lang, text, say("expired", lang), LiveAction(kind="cancelled"))
    place = await db.add_place(user.id, pending)
    return await _respond(
        user, lang, text, say("place_saved", lang, title=place.name, list=place.list_name),
        LiveAction(kind="saved", title=place.name, place=_place_card(pending)),
    )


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
