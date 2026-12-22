"""Scheduled work on Vercel, replacing the in-process loops main.py runs locally.

"schedules" in vercel.json calls this every 15 minutes, the most often the Hobby
plan allows (and it may start up to 15 minutes late), so a "1 hour before"
reminder can arrive up to about half an hour later than that. The URL is public;
Vercel proves itself with CRON_SECRET.
"""

import asyncio
import logging
import os
import secrets

from fastapi import APIRouter, Header, HTTPException

import backups
import db
import scheduler

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.post("/run", include_in_schema=False)
async def run_jobs(authorization: str = Header(default="")) -> dict:
    secret = os.getenv("CRON_SECRET", "")
    if not secret or not secrets.compare_digest(authorization.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(status_code=401, detail="Unauthorized")
    # Independent: one failing must not stop the other.
    reminders, purged, backed_up = await asyncio.gather(
        scheduler.send_due_reminders(), db.purge_expired_community(), backups.run_due(), return_exceptions=True
    )
    failed = [r for r in (reminders, purged, backed_up) if isinstance(r, BaseException)]
    for exc in failed:
        logger.error("Scheduled job failed", exc_info=exc)
    if failed:
        raise HTTPException(status_code=500, detail="A scheduled job failed; see the logs.")
    return {"reminders_sent": reminders, "messages_purged": purged[0], "images_purged": purged[1], "backups": backed_up}
