"""Diary backups to the person's own Google Drive: on request, or on a schedule they choose.

Scheduled backups run from routes/jobs.py on Vercel (every 15 minutes) and from
the loop below locally. Each one updates the same Google Doc.
"""

import asyncio
import logging
import time as _time
from uuid import UUID

import daily
import db
import google_client
from models import UserOut

logger = logging.getLogger(__name__)

TICK_SECONDS = 300
MAX_PAGES_WRITTEN = 10  # pages the AI writes per backup; older gaps are filled by later ones
# Stop starting new backups after this long; Vercel ends the request at 300 s.
RUN_SECONDS = 150


async def _write_missing_pages(user: UserOut) -> None:
    """Diary pages are normally written when someone opens a day; a backup shouldn't depend on that."""
    for day in await db.days_needing_page(user.id, MAX_PAGES_WRITTEN):
        try:
            await daily.summary_for(user, day)
        except RuntimeError as exc:
            logger.warning("Backup goes on without the page for one day: %s", exc)


async def back_up(user: UserOut) -> tuple[str | None, int]:
    """Copy the diary to Drive now. Returns (link, pages); no link when there is nothing to save."""
    await _write_missing_pages(user)
    pages = await db.day_pages(user.id)
    url = await google_client.export_diary(user.id, pages) if pages else None
    await db.backup_finished(user.id, None)
    return url, len(pages)


async def _scheduled(user_id: UUID) -> bool:
    record = await db.fetch_user(user_id)
    try:
        await back_up(UserOut.model_validate(record))
        return True
    except google_client.NotConnected:
        await db.backup_finished(user_id, "reconnect")
    except Exception:
        logger.exception("Scheduled diary backup failed; it will be tried again")
        await db.backup_finished(user_id, "failed")
    return False


async def run_due() -> int:
    """Run every backup that is due. Returns how many succeeded."""
    if not google_client.configured():
        return 0
    started, done = _time.monotonic(), 0
    while _time.monotonic() - started < RUN_SECONDS:
        # Claimed in the database, so overlapping runs never do the same one.
        due = await db.claim_due_backups(4)
        if not due:
            break
        done += sum(await asyncio.gather(*(_scheduled(user_id) for user_id in due)))
    return done


async def run_forever() -> None:
    while True:
        try:
            await run_due()
        except Exception:
            logger.exception("Backup run failed")
        await asyncio.sleep(TICK_SECONDS)
