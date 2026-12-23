"""What the person's own entries show over time: topics on heavy days, how events
turned out, the weekly reflection, and the summary they can share.

Counts come from the database, never from a model. Wording is about what came up
together ("on 4 of your 6 heavy days"), never about what caused what.
"""

import hashlib
import json
import logging
from datetime import date, datetime, time, timedelta
from typing import Optional
from uuid import UUID

from fpdf import FPDF

import db
import safety
import sarvam_client
import scheduler
import trends
from models import LANGUAGES, TOPICS, UserOut

logger = logging.getLogger(__name__)

# Below these there isn't enough to say anything about topics.
MIN_HEAVY_DAYS = 3
MIN_TOPIC_DAYS = 2
_HEAVY_SHARE = 0.5

_FEELING_RANK = {"negative": 0, "mixed": 1, "neutral": 1, "positive": 2}


def _today() -> date:
    return datetime.now(scheduler.TZ).date()


# --- topics on heavy days ---

def topic_map(rows: list[dict]) -> dict:
    """How often each topic came up on heavy days and on the other days.

    A heavy day is one where at least half of the moments were negative. Days
    whose entries were never given a topic (older entries) are left out.
    """
    days: dict[date, list[dict]] = {}
    for r in rows:
        if r["topic"]:
            days.setdefault(r["day"], []).append(r)
    heavy, other = [], []
    for moments in days.values():
        negatives = sum(m["sentiment"] == "negative" for m in moments)
        (heavy if negatives / len(moments) >= _HEAVY_SHARE else other).append({m["topic"] for m in moments})
    topics = [
        {
            "topic": t, "label": label,
            "heavy_days": sum(t in seen for seen in heavy),
            "other_days": sum(t in seen for seen in other),
        }
        for t, label in TOPICS.items() if t != "other"
    ]
    enough = len(heavy) >= MIN_HEAVY_DAYS
    shown = [t for t in topics if t["heavy_days"] >= MIN_TOPIC_DAYS] if enough else []
    shown.sort(key=lambda t: (-t["heavy_days"], t["other_days"]))
    return {
        "heavy_days": len(heavy), "other_days": len(other), "enough": enough,
        "needed": MIN_HEAVY_DAYS, "topics": shown,
    }


async def sources(user_id: UUID, days: int) -> dict:
    """The topic map, and how events turned out compared with the feeling before them."""
    start = _today() - timedelta(days=days - 1)
    result = topic_map(await db.entries_since(user_id, start))
    events = await db.follow_ups_since(user_id, start)
    dreaded = [e for e in events if e["before"] == "negative"]
    return {
        **result,
        "events": events[:10],
        "dreaded": len(dreaded),
        "went_better": sum(_FEELING_RANK[e["after"]] > _FEELING_RANK["negative"] for e in dreaded),
    }


# --- "How did it go?" ---

# Asked from two hours after an event starts, or that evening when it had no time.
_AFTER = timedelta(hours=2)
_EVENING = time(19, 0)
_NOON = time(12, 0)
_ASK_FOR_DAYS = 3


async def follow_up(user_id: UUID, now: Optional[datetime] = None) -> Optional[dict]:
    """The latest event that is over and hasn't been asked about, if any."""
    now = now or datetime.now(scheduler.TZ)
    for e in await db.events_to_follow_up(user_id, now.date() - timedelta(days=_ASK_FOR_DAYS), now.date()):
        starts = datetime.combine(e["event_date"], e["event_time"] or _NOON, scheduler.TZ)
        ready = starts + _AFTER if e["event_time"] else datetime.combine(e["event_date"], _EVENING, scheduler.TZ)
        # Only events they looked ahead to: one written about afterwards already says how it went.
        # The phrase check covers entries from before self-harm words were kept out of events.
        if e["created_at"] < starts and now >= ready and not safety.matches_crisis_phrase(e["raw_text"]):
            return {"id": e["id"], "title": e["title"], "event_date": e["event_date"]}
    return None


# --- weekly reflection ---

_WEEK_PROMPT = """You write a short weekly reflection for a student, from the numbered moments they
told their journaling app, HealAura, in the last 7 days. "You" in their words means the app.

- "summary": 2 to 4 warm, plain sentences to the student ("you"), about how the week went and what kept
  coming up. Use only what is in the moments. No advice, no diagnosis, no guesses about causes, no praise
  for things they didn't do. Leave out questions to the app itself.
- "wins": the numbers of up to 3 moments that were good, or that took effort. Only numbers from the
  list. Empty if there are none.
Write the summary in {language}.

Respond ONLY with JSON: {{"summary": "...", "wins": [numbers]}}"""

_MIN_WEEK_ENTRIES = 3


async def _write_week(user: UserOut, moments: list[dict]) -> tuple[str, list[str]]:
    listed = "\n".join(
        f"{i}. {m['day']:%A} ({m['sentiment']}): {' '.join(m['segment_text'].split())[:300]}"
        for i, m in enumerate(moments, 1)
    )
    content = await sarvam_client.chat_completion(
        _WEEK_PROMPT.format(language=LANGUAGES.get(user.language or "", "English")),
        listed, temperature=0.4, max_tokens=600,
    )
    try:
        data = json.loads(content[content.index("{") : content.rindex("}") + 1])
        summary = str(data["summary"]).strip()[:1200]
        picked = [n for n in data.get("wins") or [] if type(n) is int and 1 <= n <= len(moments)]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise RuntimeError("Couldn't write your week right now. Try again in a moment.") from exc
    if not summary:
        raise RuntimeError("Couldn't write your week right now. Try again in a moment.")
    # Their own words, so a win can't be invented; and never a moment that felt bad.
    wins = [moments[n - 1] for n in dict.fromkeys(picked)]
    return summary, [w["segment_text"][:200] for w in wins if w["sentiment"] != "negative"][:3]


async def week(user: UserOut) -> dict:
    """The last 7 days: a short summary, wins, topics and what's coming up.

    Raises RuntimeError if the model can't be reached and nothing is saved.
    """
    today = _today()
    start = today - timedelta(days=6)
    rows = [r for r in await db.entries_since(user.id, start) if r["message_id"] and not r["is_fallback"]]
    # As in the diary, self-harm words are never repeated or sent on.
    safe = [r for r in rows if not safety.matches_crisis_phrase(r["raw_text"])]
    coming = [
        {"title": e.event_title or e.segment_text, "event_date": e.event_date, "event_time": e.event_time}
        for e in await db.fetch_upcoming_events(user.id)
        if e.event_date <= today + timedelta(days=7) and not safety.matches_crisis_phrase(e.raw_text)
    ]
    result = {
        "start": start, "end": today, "days_written": len({r["day"] for r in rows}),
        "very_heavy": len(safe) < len(rows), "upcoming": coming[:5], "summary": None, "wins": [],
        "topics": [], "enough": len(safe) >= _MIN_WEEK_ENTRIES,
    }
    counts = {t: len({r["day"] for r in safe if r["topic"] == t}) for t in TOPICS if t != "other"}
    result["topics"] = [
        {"label": TOPICS[t], "days": n} for t, n in sorted(counts.items(), key=lambda x: -x[1]) if n >= 2
    ][:3]
    if not result["enough"]:
        return result
    fingerprint = hashlib.sha256(json.dumps(
        [user.language, *([str(r["id"]), r["sentiment"]] for r in safe)]
    ).encode()).hexdigest()
    saved = await db.get_week_reflection(user.id, fingerprint)
    if saved is None:
        summary, wins = await _write_week(user, safe)
        await db.save_week_reflection(user.id, fingerprint, summary, wins)
        saved = {"summary": summary, "wins": wins}
    return {**result, **saved}


# --- the summary they can share ---

_INK, _SOFT, _LINE, _BAR = (36, 24, 18), (120, 98, 88), (225, 212, 204), (224, 80, 95)


def _pdf(period: str, trend, topics: Optional[dict], events: Optional[dict]) -> bytes:
    """One page of numbers. No journal text, event names or friends' names, by design."""
    pdf = FPDF()
    pdf.set_title("Mood summary")
    pdf.set_margins(18, 18)
    pdf.add_page()

    def text(line: str, size: float = 10.5, style: str = "", colour=_INK, gap: float = 5.5) -> None:
        pdf.set_font("helvetica", style, size)
        pdf.set_text_color(*colour)
        pdf.multi_cell(0, gap, line, new_x="LMARGIN", new_y="NEXT")

    def heading(line: str) -> None:
        pdf.ln(5)
        text(line, 13, "B", gap=7)

    text("Mood summary", 20, "B", gap=10)
    text(period, colour=_SOFT)
    text("Name (optional): ______________________________", colour=_SOFT, gap=9)
    text(
        "Made with HealAura, a daily reflection app, and shared by the person it is about. It has counts only, "
        "nothing they wrote. Moods are an AI's reading of short entries, corrected by the person where they "
        "chose to. This is not a diagnosis or a screening result.",
        9, colour=_SOFT, gap=4.5,
    )

    written = [d for d in trend.days if d.total]
    moments = sum(trend.totals.values())
    heading("Overview")
    text(f"Days with entries: {len(written)} of {len(trend.days)}")
    text(f"Moments recorded: {moments}")
    for key, label in (("positive", "Positive"), ("neutral", "Neutral"), ("mixed", "Mixed"), ("negative", "Negative")):
        n = trend.totals[key]
        text(f"{label}: {n} ({round(100 * n / moments) if moments else 0}%)")

    heading("Negative share of each day's moments")
    left, top, width, height = pdf.l_margin + 10, pdf.get_y() + 2, pdf.epw - 10, 38
    pdf.set_font("helvetica", "", 8)
    pdf.set_text_color(*_SOFT)
    pdf.set_draw_color(*_LINE)
    for share in (0, 0.5, 1):
        y = top + height * (1 - share)
        pdf.line(left, y, left + width, y)
        pdf.set_xy(pdf.l_margin, y - 2)
        pdf.cell(9, 4, f"{share:.0%}", align="R")
    slot = width / len(trend.days)
    pdf.set_fill_color(*_BAR)
    for i, d in enumerate(trend.days):
        if d.negative_share:
            bar = height * d.negative_share
            pdf.rect(left + slot * i + slot * 0.15, top + height - bar, slot * 0.7, bar, style="F")
        elif d.total:  # a day with entries and nothing negative still shows
            pdf.rect(left + slot * i + slot * 0.15, top + height - 0.6, slot * 0.7, 0.6, style="F")
    for i, align in ((0, "L"), (len(trend.days) - 1, "R")):
        pdf.set_xy(left, top + height + 1)
        pdf.cell(width, 4, f"{trend.days[i].day:%d %b}", align=align)
    pdf.set_xy(pdf.l_margin, top + height + 6)
    text("Days without a bar had no entries.", 8.5, colour=_SOFT, gap=4.5)

    if topics and topics["topics"]:
        heading("Topics on heavier days")
        text(
            f"Heavier days (at least half of the moments negative): {topics['heavy_days']}. "
            f"Other days: {topics['other_days']}. Topics are what came up, not what caused it.",
            9, colour=_SOFT, gap=4.5,
        )
        for t in topics["topics"]:
            text(
                f"{t['label']}: {t['heavy_days']} of {topics['heavy_days']} heavier days, "
                f"{t['other_days']} of {topics['other_days']} other days"
            )
    if events and events["dreaded"]:
        heading("Events")
        n = events["dreaded"]
        text(
            f"Events they felt negative about beforehand, and later rated: {n}. "
            f"Rated better than that afterwards: {events['went_better']}."
        )
    heading("If support is needed now (India)")
    text("Tele-MANAS: 14416 or 1-800-891-4416, free, 24x7. Emergency: 112.")
    return bytes(pdf.output())


async def report(user_id: UUID, days: int, include_topics: bool) -> bytes:
    trend = await trends.build(user_id, days)
    found = await sources(user_id, days)
    period = f"{trend.days[0].day:%d %B %Y} to {trend.days[-1].day:%d %B %Y}"
    return _pdf(period, trend, found if include_topics else None, found)
