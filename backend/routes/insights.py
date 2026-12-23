"""Check-ins, topics, the weekly reflection, the shareable summary and the safety plan."""

import logging
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response

import agent
import auth
import db
import insights
from models import FollowUpIn, SafetyPlan, UserOut

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/entries", tags=["insights"])


@router.get("/checkins")
async def checkins(user: UserOut = Depends(auth.get_current_user)) -> dict:
    """What HealAura would like to ask right now: about telling friends, and about a past event."""
    friends: list[str] = []
    if await db.friend_ask_open(user.id, agent.ASK_OPEN_HOURS):
        friends = [f.name for f in await db.list_friends(user.id)]
    return {"friends": friends, "event": await insights.follow_up(user.id)}


@router.post("/{entry_id}/followup")
async def answer_follow_up(
    entry_id: UUID, payload: FollowUpIn, user: UserOut = Depends(auth.get_current_user)
) -> dict:
    """How an event went, next to how they felt about it before. Without an answer, it isn't asked again."""
    done = await db.answer_follow_up(user.id, entry_id, payload.felt)
    if done is None:
        raise HTTPException(status_code=404, detail="That event isn't waiting for an answer.")
    return done


@router.get("/sources")
async def sources(
    days: int = Query(default=30, ge=7, le=180), user: UserOut = Depends(auth.get_current_user)
) -> dict:
    """Which topics came up on heavy days, and how events turned out."""
    return await insights.sources(user.id, days)


@router.get("/week")
async def week(user: UserOut = Depends(auth.get_current_user)) -> dict:
    try:
        return await insights.week(user)
    except RuntimeError as exc:
        logger.warning("Weekly reflection failed: %s", exc)
        raise HTTPException(status_code=502, detail="Couldn't write your week right now. Try again in a moment.") from exc


@router.get("/report.pdf")
async def report(
    days: int = Query(default=30, ge=7, le=180),
    topics: bool = True,
    user: UserOut = Depends(auth.get_current_user),
) -> Response:
    """A mood summary to download. Only the person can make it, and HealAura sends it to nobody."""
    return Response(
        await insights.report(user.id, days, topics),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="mood-summary.pdf"', "Cache-Control": "no-store"},
    )


@router.get("/safety-plan")
async def get_safety_plan(user: UserOut = Depends(auth.get_current_user)) -> Optional[SafetyPlan]:
    saved = await db.get_safety_plan(user.id)
    return SafetyPlan.model_validate_json(saved) if saved else None


@router.put("/safety-plan")
async def save_safety_plan(payload: SafetyPlan, user: UserOut = Depends(auth.get_current_user)) -> SafetyPlan:
    await db.save_safety_plan(user.id, payload.model_dump_json())
    return payload
