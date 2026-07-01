from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity
from app.schemas.offattack import OffAttackActiveList, OffAttackSessionRead, OffAttackStart
from app.services.accounts_service import accounts_service
from app.services.characters_service import characters_service
from app.services.dashboard_service import dashboard_service
from app.services.offattack_service import offattack_service

router = APIRouter(prefix="/offattack", tags=["offattack"])


@router.post("/{account_id}/start", response_model=OffAttackSessionRead)
def start_offattack(
    account_id: int,
    body: OffAttackStart,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    account = accounts_service.get(db, account_id, current_user.id)
    if not account:
        raise HTTPException(status_code=404, detail="Conta não encontrada")

    character = characters_service.get_by_account_id(db, account_id, current_user.id)
    if not character:
        raise HTTPException(status_code=404, detail="Personagem não encontrado para esta conta")

    # Duracao: pedido explicito -> override da conta -> setting do usuario -> 12h.
    duration = body.duration_hours or account.offattack_duration_hours
    if not duration:
        duration = dashboard_service._offattack_default_duration(db, current_user.id)
    oa = offattack_service.start(db, account_id, duration, last_server=body.server)

    from datetime import datetime, timezone

    started = oa.started_at
    if isinstance(started, str):
        started = datetime.fromisoformat(started)
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)

    now = datetime.now(timezone.utc)
    elapsed = (now - started).total_seconds()
    total = oa.duration_hours * 3600
    remaining = max(0, total - elapsed)
    progress = min(100.0, (elapsed / total) * 100) if total > 0 else 100.0

    return {
        "id": oa.id,
        "account_id": account.id,
        "login": account.login,
        "nome": character.nome,
        "duration_hours": oa.duration_hours,
        "status": oa.status,
        "started_at": oa.started_at.isoformat() if hasattr(oa.started_at, "isoformat") else str(oa.started_at),
        "ended_at": None,
        "remaining_seconds": remaining,
        "progress_pct": round(progress, 1),
    }


@router.post("/{account_id}/expire")
def expire_offattack(
    account_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    account = accounts_service.get(db, account_id, current_user.id)
    if not account:
        raise HTTPException(status_code=404, detail="Conta não encontrada")

    result = offattack_service.expire(db, account_id)
    if not result:
        raise HTTPException(status_code=404, detail="Nenhuma sessão ativa encontrada para esta conta")
    return {"message": "Sessão off attack marcada como expirada"}


@router.post("/reset-all")
def reset_all_offattacks(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    count = offattack_service.reset_all(db, current_user.id)
    return {"reset": count}


@router.post("/expire-all")
def expire_all_offattacks(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    count = offattack_service.expire_all(db, current_user.id)
    return {"expired": count}


@router.post("/{account_id}/stop")
def stop_offattack(
    account_id: int,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    account = accounts_service.get(db, account_id, current_user.id)
    if not account:
        raise HTTPException(status_code=404, detail="Conta não encontrada")

    result = offattack_service.stop(db, account_id)
    if not result:
        raise HTTPException(status_code=404, detail="Nenhuma sessão ativa encontrada para esta conta")
    return {"message": "Sessão off attack encerrada"}


@router.get("/active", response_model=OffAttackActiveList)
def get_active_sessions(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    return offattack_service.get_active_sessions(db, current_user.id)
