"""'Your daily day life': a diary page written from a day's entries.

HealAura is a diary at heart. At any point in the day, this turns what the
person said (and what HealAura picked up: memories, events, tasks, feelings)
into a short first-person diary page, in their language. It is regenerated only
when there are new entries since the last page, so revisiting is free.
"""

import json
import logging
import re
from datetime import date
from typing import Optional
from uuid import UUID

import db
import safety
import sarvam_client
from models import LANGUAGES, UserOut

logger = logging.getLogger(__name__)

PROMPT = """You write the person's diary for them. You are given everything they told
their journaling app today, plus what the app picked up (memories, events, tasks, and
how each moment felt). Write today's diary page.

{who}
Everything was said TO the app, which is called HealAura. "You" in their words means the app, never
a person in their life. Questions to the app, tests of it ("who are you", "what is 1+1", "hello") and
commands are not part of their day: leave them out of the story, the title, the mood and the highlights.

Rules:
- First person, as the person themself ("Today I ..."), warm and honest, like a real diary.
- Up to 170 words for "body", and only as long as what they shared: a few words from them make one
  or two sentences. Weave the moments into a flowing story of the day, in order.
  Keep their own words and small details where you can. Don't invent anything:
  no feelings, people or family ties they didn't state.
- Name feelings plainly; don't diagnose or give advice. If the day was hard, be gentle.
- If they mentioned self-harm or not wanting to live, don't repeat details; write one gentle
  line that today was very heavy and that reaching out matters.
- Write in the language they mostly wrote in today (Tanglish stays Tanglish, Hinglish stays
  Hinglish, English stays English). If unclear, use: {language}.

Respond ONLY with JSON, no markdown fences:
{{"title": "a short title for the day, 3-7 words",
  "body": "the diary page",
  "mood": "one or two words for the overall feeling",
  "highlights": ["up to 3 short moments worth remembering"],
  "looking_ahead": ["upcoming events or tasks they mentioned, short; empty if none"]}}"""

_FENCE_RE = re.compile(r"^```(?:json)?\\s*|\\s*```$")


PICK_PROMPT = """Each numbered line is something a person said to HealAura, their journaling app.
List ONLY the lines that are just talk to the app itself: greetings, asking who or what it is or what
it can do ("who are you", "how can you help me", "what can you do for me"), quiz questions
("what is 1+1"), mic tests and commands. "You" means the app.
Never list a line that tells anything about their own life, in any language, including Tamil, Hindi,
Tanglish and Hinglish: what they did or ate, plans, people, feelings, wishes or worries.
If you are unsure about a line, don't list it.
Respond ONLY with JSON: {"app_only": [numbers]}, with an empty list if there are none."""


async def _about_their_day(messages: list) -> list:
    """Only the turns worth a diary. Raises RuntimeError if the model can't be reached."""
    numbered = "\n".join(f"{i}. {' '.join(m.content.split())}" for i, m in enumerate(messages, 1))
    content = await sarvam_client.chat_completion(PICK_PROMPT, numbered, temperature=0, max_tokens=400)
    try:
        picked = json.loads(content[content.index("{") : content.rindex("}") + 1])["app_only"]
        return [m for i, m in enumerate(messages, 1) if i not in picked]
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning("Couldn't sort the day's turns, using them all: %s", type(exc).__name__)
        return messages


# Pages for days with nothing to retell: (title, body). Fixed, because a model
# asked to write about nothing makes things up.
_QUIET = {
    "en": ("A quiet day", "I looked in on HealAura today."),
    "ta": ("அமைதியான நாள்", "இன்று HealAura-வை வந்து பார்த்தேன்."),
    "tanglish": ("Amaidhiyaana naal", "Inaiku HealAura-va vandhu paathen."),
    "hi": ("एक शांत दिन", "आज मैंने HealAura खोलकर देखा।"),
    "hinglish": ("Ek shaant din", "Aaj maine HealAura khol kar dekha."),
}
_HEAVY = {
    "en": ("A very heavy day", "Today was very heavy. Reaching out to someone matters."),
    "ta": ("மிகவும் கனமான நாள்", "இன்று மிகவும் கனமாக இருந்தது. யாரிடமாவது பேசுவது முக்கியம்."),
    "tanglish": ("Romba heavy-aana naal", "Inaiku romba heavy-a irundhuchu. Yaarkittayaavadhu pesradhu mukkiyam."),
    "hi": ("बहुत भारी दिन", "आज का दिन बहुत भारी था। किसी से बात करना ज़रूरी है।"),
    "hinglish": ("Bahut bhaari din", "Aaj ka din bahut bhaari tha. Kisi se baat karna zaroori hai."),
}


def _material(messages, entries, heavy: bool = False) -> str:
    if heavy:
        # Their exact words are left out: this page can be copied to Google Drive.
        note = (
            "They also shared something very painful. Say only that today was very heavy and that reaching "
            "out matters. Don't say or hint what it was."
        )
        return f"{_material(messages, entries)}\n\n{note}"
    lines = ["What they said today (in order):"]
    for m in messages:
        if m.role == "user":
            lines.append(f"- [{m.created_at.strftime('%H:%M')}] {m.content}")
    if entries:
        lines.append("\nWhat the app picked up:")
        for e in entries:
            kind = e.corrected_type or e.entry_type
            feel = e.corrected_sentiment or e.sentiment
            extra = ", ".join(
                x for x in (
                    f"with {e.person}" if e.person else "",
                    f"on {e.event_date}" if e.event_date else "",
                    f"at {e.event_time.strftime('%H:%M')}" if e.event_time else "",
                ) if x
            )
            lines.append(f"- {kind} ({feel}){': ' + extra if extra else ''}: {e.segment_text}")
    return "\n".join(lines)


def _parse(content: str) -> Optional[dict]:
    text = _FENCE_RE.sub("", (content or "").strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    title, body = str(data.get("title", "")).strip(), str(data.get("body", "")).strip()
    if not title or not body:
        return None

    def strings(key: str) -> list[str]:
        value = data.get(key) or []
        return [str(v).strip()[:160] for v in value if str(v).strip()][:5] if isinstance(value, list) else []

    return {
        "title": title[:120],
        "body": body[:3000],
        "mood": (str(data.get("mood") or "").strip()[:40] or None),
        "highlights": strings("highlights"),
        "looking_ahead": strings("looking_ahead"),
    }


async def summary_for(user: UserOut, day: date, *, refresh: bool = False) -> Optional[dict]:
    """The diary page for one day, generating it if it's missing or out of date.

    Returns None when the person wrote nothing that day. Raises RuntimeError if
    the model can't be reached and there's no earlier page to show.
    """
    messages = [m for m in await db.fetch_messages_by_date(user.id, day) if m.role == "user" and m.kind != "action"]
    if not messages:
        return None
    existing = await db.get_day_summary(user.id, day)
    if existing and existing["entry_count"] == len(messages) and not refresh:
        return existing

    try:
        told = await _about_their_day(messages)
    except RuntimeError:
        if existing:
            return existing  # stale beats nothing
        raise
    kept = {m.id for m in told}
    entries = [e for e in await db.fetch_entries_by_date(user.id, day) if e.message_id is None or e.message_id in kept]
    if not told:
        entries = []
    safe = [m for m in told if not safety.matches_crisis_phrase(m.content)]
    heavy = len(safe) < len(told)
    if heavy:
        kept = {m.id for m in safe}
        entries = [e for e in entries if e.message_id in kept and not safety.matches_crisis_phrase(e.segment_text)]
    if not safe:
        pages = _HEAVY if heavy else _QUIET
        title, body = pages.get(user.language or "", pages["en"])
        page = {"title": title, "body": body, "mood": None, "highlights": [], "looking_ahead": []}
        return await db.save_day_summary(user.id, day, page, len(messages))
    who = (
        f"The person writing is {user.preferred_name}. That name is themself (\"I\"), not someone they met."
        if user.preferred_name else "You don't know the person's name."
    )
    language = LANGUAGES.get(user.language or "", "English")
    try:
        content = await sarvam_client.chat_completion(
            PROMPT.format(language=language, who=who), _material(safe, entries, heavy), temperature=0.6, max_tokens=900
        )
    except RuntimeError:
        if existing:
            return existing  # stale beats nothing
        raise
    data = _parse(content)
    if data is None:
        logger.warning("Unparseable day summary: %r", (content or "")[:200])
        if existing:
            return existing
        raise RuntimeError("Couldn't write today's page right now. Try again in a moment.")
    return await db.save_day_summary(user.id, day, data, len(messages))
