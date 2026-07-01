import httpx
from fastapi import APIRouter, Depends, HTTPException

from app.core.deps import CurrentUser, get_current_identity
from app.schemas.events import EventsScheduleRead
from app.services.events_service import events_service

router = APIRouter(prefix="/events/schedule", tags=["events"])


@router.get("", response_model=EventsScheduleRead)
async def get_events_schedule(current_user: CurrentUser = Depends(get_current_identity)):
    try:
        return await events_service.get_schedule()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Erro ao sincronizar agenda do MEGAMU: {exc}")
