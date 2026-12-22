from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

import auth
import db
import google_client
import live_agent
from models import EntryOut, EventEdit, EventSaved, UserOut

router = APIRouter(prefix="/events", tags=["events"])


@router.get("", response_model=list[EntryOut])
async def get_events(user: UserOut = Depends(auth.get_current_user)) -> list[EntryOut]:
    """Return the user's upcoming dated events, soonest first, as reminder cards."""
    return await db.fetch_upcoming_events(user.id)


async def _find(user: UserOut, entry_id: UUID) -> EntryOut:
    event = await db.get_event(user.id, entry_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Reminder not found")
    return event


@router.post("/{entry_id}/title")
async def suggest_title(entry_id: UUID, user: UserOut = Depends(auth.get_current_user)) -> dict:
    """A short neutral name to start from, for reminders found in journal entries."""
    event = await _find(user, entry_id)
    return {"title": event.event_title or await live_agent.neutral_title(event.segment_text)}


@router.put("/{entry_id}", response_model=EventSaved)
async def save_event(
    entry_id: UUID, payload: EventEdit, user: UserOut = Depends(auth.get_current_user)
) -> EventSaved:
    """Save changes, and update Google Calendar if it's there already or they asked to add it."""
    event = await _find(user, entry_id)
    now = datetime.now()
    if payload.event_date < now.date():
        raise HTTPException(status_code=400, detail="That day has already passed.")
    saved = await db.edit_event(user.id, entry_id, payload.title, payload.event_date, payload.event_time)
    calendar = "off"
    if payload.add_to_calendar or event.calendar_synced_at:
        calendar = await google_client.sync_event(user.id, saved)
        saved = await _find(user, entry_id)
    return EventSaved(event=saved, calendar=calendar)


@router.delete("/{entry_id}")
async def remove_event(entry_id: UUID, user: UserOut = Depends(auth.get_current_user)) -> dict:
    """Remove a reminder here and in Google Calendar. The journal entry stays."""
    event = await _find(user, entry_id)
    calendar_left = False
    if event.calendar_synced_at:
        try:
            await google_client.remove_event(user.id, entry_id)
        except google_client.NotConnected:
            calendar_left = True  # access is gone, so only they can remove that copy
        except google_client.GoogleError as exc:
            raise HTTPException(
                status_code=502, detail="Google Calendar didn't respond, so nothing was removed. Try again."
            ) from exc
    await db.dismiss_event(user.id, entry_id)
    return {"status": "ok", "calendar_copy_left": calendar_left}
