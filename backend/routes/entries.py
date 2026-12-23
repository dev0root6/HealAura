import asyncio
import io
import logging

from datetime import date
from typing import Literal, Optional

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

import agent
import auth
import backchannel
import classify
import daily
import db
import google_client
import safety
import trends
import voice
from models import (
    AudioEntryResponse,
    EntryCorrection,
    EntryRequest,
    EntryResponse,
    EntryOut,
    MessageOut,
    Segment,
    SpeechRequest,
    SuggestRequest,
    TrendsOut,
    UserOut,
)

# Roughly 10 minutes of Opus at speech bitrates; the endpoint is for a couple
# of minutes of talking, not for uploading media.
MAX_AUDIO_BYTES = 15 * 1024 * 1024

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/entries", tags=["entries"])


@router.post("", response_model=EntryResponse)
async def create_entries(
    payload: EntryRequest, user: UserOut = Depends(auth.get_current_user)
) -> EntryResponse:
    """Store one entry and answer it: a short acknowledgement, or a real reply in "long" mode.

    Classification and the reply are independent, so they run concurrently —
    the user waits for one round trip, not two.
    """
    raw_text = payload.raw_text.strip()
    if not raw_text:
        raise HTTPException(status_code=400, detail="raw_text cannot be empty")
    return await finish_entry(user, raw_text, await think(user, raw_text, payload.mode))


async def _reply(user: UserOut, raw_text: str, mode: str) -> tuple[str, bool, bool]:
    if mode == "long":
        # Earlier turns are read before this entry is stored, so they exclude it.
        history, week = await asyncio.gather(db.recent_conversation(user.id), google_client.upcoming(user.id))
        return await backchannel.converse(raw_text, history, user.language, user.preferred_name, week)
    return await backchannel.respond(raw_text, user.language)


async def _classify(user: UserOut, raw_text: str):
    return await classify.classify_with_confidence(raw_text, await db.recent_corrections(user.id))


async def think(user: UserOut, raw_text: str, mode: str):
    """Classify an entry and write the reply, without storing anything yet."""
    return await asyncio.gather(
        _classify(user, raw_text),
        _reply(user, raw_text, mode),
        return_exceptions=True,
    )


async def finish_entry(
    user: UserOut, raw_text: str, thought, *, language_code: Optional[str] = None,
    events: bool = True, crisis: bool = False,
) -> EntryResponse:
    """Store what think() worked out. Shared by typed, spoken and live entries.

    events=False leaves out upcoming events, for when live talk is asking about one.
    crisis=True means another check already found signs of self-harm.
    """
    classified, answered = thought
    if isinstance(classified, BaseException):
        logger.warning("Sarvam classification failed for entry: %s", classified)
        raise HTTPException(status_code=502, detail=str(classified)) from classified
    if isinstance(answered, BaseException):
        # respond() handles its own failures; this is belt-and-braces so a
        # surprise never costs the user their entry.
        logger.warning("Backchannel raised unexpectedly: %s", answered)
        answered = ("hmm", False, False)
    reply_text, needs_support, model_crisis = answered
    # The phrase safety net also covers the back-channel's fallback paths,
    # which report no flags at all.
    crisis = safety.is_crisis(raw_text, model_crisis or crisis)
    needs_support = needs_support or crisis

    segments, used_fallback = classified
    if not events:
        segments = [s for s in segments if not (s.type == "event" and s.event_date)]
    if crisis:
        segments = _without_events(segments)
    user_msg = await db.insert_message(user.id, "user", raw_text, language_code=language_code)
    stored = await db.insert_segments(
        user.id, raw_text, segments, is_fallback=used_fallback, message_id=user_msg.id
    )
    if used_fallback:
        logger.warning("Stored fallback (unclassified) segments for: %r", raw_text)

    reply = await db.insert_message(
        user.id,
        "assistant",
        reply_text,
        needs_support=needs_support,
        crisis=crisis,
        language_code=language_code,
    )
    # The well-being agent decides, from recent context, whether to reach out or
    # to ask first. It never raises.
    await agent.evaluate_and_alert(user, needs_support=needs_support, crisis=crisis)
    return EntryResponse(entries=stored, reply=reply)


def _without_events(segments: list[Segment]) -> list[Segment]:
    """Keep self-harm words out of reminders, the calendar and "How did it go?".

    Only the lines that contain them lose their date. When no single line does (the
    model saw it in the whole message), all of them do, to be safe.
    """
    flagged = [safety.matches_crisis_phrase(s.segment_text) for s in segments]
    return [
        s.model_copy(update={"type": "memory" if s.type == "event" else s.type, "event_date": None, "event_time": None})
        if hit or not any(flagged) else s
        for s, hit in zip(segments, flagged)
    ]


@router.get("", response_model=list[EntryOut])
async def get_entries(
    day: Optional[date] = Query(default=None, alias="date"),
    user: UserOut = Depends(auth.get_current_user),
) -> list[EntryOut]:
    """Return entries created on the given date (default: today)."""
    target = day or date.today()
    return await db.fetch_entries_by_date(user.id, target)

@router.patch("/{entry_id}", response_model=EntryOut)
async def correct_entry(
    entry_id: UUID, payload: EntryCorrection, user: UserOut = Depends(auth.get_current_user)
) -> EntryOut:
    """Confirm an entry's classification, optionally correcting type/sentiment."""
    updated = await db.update_entry(
        user.id,
        entry_id,
        corrected_type=payload.corrected_type,
        corrected_sentiment=payload.corrected_sentiment,
        topic=payload.topic,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Entry not found")
    if updated.calendar_synced_at and (updated.corrected_type or updated.entry_type) != "event":
        try:
            await google_client.remove_event(user.id, entry_id)
            await db.set_calendar_synced(entry_id, False)
        except google_client.GoogleError as exc:
            logger.warning("Could not remove a corrected entry from the calendar: %s", exc)
    return updated


@router.get("/day")
async def day_summary(
    day: Optional[date] = Query(default=None, alias="date"),
    refresh: bool = False,
    user: UserOut = Depends(auth.get_current_user),
) -> dict:
    """'Your daily day life': the diary page for a day (default today), plus days to browse."""
    target = day or date.today()
    try:
        page = await daily.summary_for(user, target, refresh=refresh)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "date": target,
        "page": page and {k: page[k] for k in ("title", "body", "mood", "highlights", "looking_ahead", "entry_count", "updated_at")},
        "days": await db.days_with_entries(user.id),
    }


@router.get("/trends", response_model=TrendsOut)
async def get_trends(
    days: int = Query(default=30, ge=7, le=180),
    user: UserOut = Depends(auth.get_current_user),
) -> TrendsOut:
    """Daily sentiment counts and a smoothed negativity score for the last `days` days."""
    return await trends.build(user.id, days)


@router.get("/messages", response_model=list[MessageOut])
async def get_messages(
    day: Optional[date] = Query(default=None, alias="date"),
    user: UserOut = Depends(auth.get_current_user),
) -> list[MessageOut]:
    """Return the conversation thread for the given date (default: today)."""
    return await db.fetch_messages_by_date(user.id, day or date.today())


@router.post("/suggest", response_model=MessageOut)
async def ask_for_suggestion(
    payload: SuggestRequest, user: UserOut = Depends(auth.get_current_user)
) -> MessageOut:
    """Answer an explicit request for advice. Only ever called on user action."""
    raw_text = payload.raw_text.strip()
    if not raw_text:
        raise HTTPException(status_code=400, detail="raw_text cannot be empty")
    try:
        advice = await backchannel.suggest(raw_text, user.language)
    except RuntimeError as exc:
        logger.warning("Sarvam suggestion failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if not advice:
        raise HTTPException(status_code=502, detail="Empty suggestion from Sarvam")
    return await db.insert_message(user.id, "assistant", advice, kind="suggestion")


@router.post("/audio", response_model=AudioEntryResponse)
async def create_entry_from_audio(
    file: UploadFile = File(...),
    mode: Literal["short", "long"] = Form("short"),
    user: UserOut = Depends(auth.get_current_user),
) -> AudioEntryResponse:
    """Transcribe a spoken entry and run it through the normal entry path.

    Transcription is awaited rather than backgrounded: the reply is the whole
    point of the interaction, and polling for it would break the conversation.
    """
    transcript, detected_language = await hear(file)
    recorded = await finish_entry(
        user, transcript, await think(user, transcript, mode), language_code=detected_language
    )
    return AudioEntryResponse(
        entries=recorded.entries, reply=recorded.reply, transcript=transcript
    )


async def hear(file: UploadFile, *, live: bool = False) -> tuple[str, Optional[str]]:
    """Check and transcribe an upload. Returns (transcript, detected language code)."""
    audio = await file.read()
    if not audio:
        raise HTTPException(status_code=400, detail="Empty audio upload")
    if len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio too large (limit 15 MB)")

    try:
        transcript, detected_language = await voice.transcribe(
            audio,
            filename=file.filename or "entry.webm",
            content_type=file.content_type or "audio/webm",
            live=live,
        )
    except RuntimeError as exc:
        logger.warning("Transcription failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    if not transcript:
        raise HTTPException(
            status_code=422, detail="Could not make out any speech in that recording"
        )

    return transcript, detected_language


@router.get("/voices")
async def list_voices(_user: UserOut = Depends(auth.get_current_user)) -> list[dict]:
    """Voices the user can pick for spoken replies, and which work right now."""
    return await voice.catalogue()


@router.post("/speech")
async def speak(
    payload: SpeechRequest, _user: UserOut = Depends(auth.get_current_user)
) -> StreamingResponse:
    """Render text as speech. Returns raw audio for the browser to play."""
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="text cannot be empty")
    try:
        audio = await voice.speak(
            text,
            language_code=payload.language_code,
            voice=payload.voice,
            tone=payload.tone,
            live=payload.live,
        )
    except RuntimeError as exc:
        logger.warning("Speech synthesis failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    # Streamed because Vercel caps ordinary responses at 4.5 MB, about 90 s of WAV.
    buffer = io.BytesIO(audio)
    chunks = iter(lambda: buffer.read(256 * 1024), b"")
    return StreamingResponse(chunks, media_type=voice.media_type(audio))
