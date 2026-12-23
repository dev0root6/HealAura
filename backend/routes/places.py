"""Places the person asked HealAura to remember. Saved by voice in routes/live.py."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

import auth
import db
from models import PlaceOut, UserOut

router = APIRouter(prefix="/entries/places", tags=["places"])


@router.get("", response_model=list[PlaceOut])
async def get_places(user: UserOut = Depends(auth.get_current_user)) -> list[PlaceOut]:
    return await db.fetch_places(user.id)


@router.delete("/{place_id}")
async def remove_place(place_id: UUID, user: UserOut = Depends(auth.get_current_user)) -> dict:
    if not await db.delete_place(user.id, place_id):
        raise HTTPException(status_code=404, detail="Place not found")
    return {"status": "ok"}
