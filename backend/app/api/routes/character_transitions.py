from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity
from app.services.character_status_transition_service import character_status_transition_service
from app.services.characters_service import characters_service

router = APIRouter(prefix="/api/character-transitions", tags=["character-transitions"])


@router.get("/character/{character_id}/transitions")
def get_character_transitions(
    character_id: int,
    limit: int = Query(100, ge=1, le=500),
    days: int = Query(7, ge=1, le=90),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    if not characters_service.get(db, character_id, current_user.id):
        raise HTTPException(status_code=404, detail="Personagem não encontrado")
    transitions = character_status_transition_service.get_transitions(db, character_id, limit, days)
    return {
        "character_id": character_id,
        "limit": limit,
        "days": days,
        "count": len(transitions),
        "transitions": transitions,
    }


@router.get("/character/{character_id}/relog-events")
def get_relog_events(
    character_id: int,
    hours: int = Query(1, ge=1, le=24),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    if not characters_service.get(db, character_id, current_user.id):
        raise HTTPException(status_code=404, detail="Personagem não encontrado")
    events = character_status_transition_service.get_recent_relog_events(db, character_id, hours)
    return {
        "character_id": character_id,
        "hours": hours,
        "count": len(events),
        "relog_events": events,
    }


@router.get("/character/{character_id}/offline-history")
def get_offline_history(
    character_id: int,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    if not characters_service.get(db, character_id, current_user.id):
        raise HTTPException(status_code=404, detail="Personagem não encontrado")
    history = character_status_transition_service.get_offline_count_history(db, character_id, limit)
    return {
        "character_id": character_id,
        "limit": limit,
        "count": len(history),
        "offline_history": history,
    }


@router.get("/character/{character_id}/status")
def get_character_current_status(
    character_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    if not characters_service.get(db, character_id, current_user.id):
        raise HTTPException(status_code=404, detail="Personagem não encontrado")
    result = character_status_transition_service.get_character_status(db, character_id)
    if not result:
        raise HTTPException(status_code=404, detail="Personagem não encontrado")
    return result
