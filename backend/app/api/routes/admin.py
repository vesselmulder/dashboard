import json
import secrets

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, require_admin_identity
from app.core.security import hash_password
from app.models.account import Account
from app.models.character import Character
from app.models.user import User
from app.schemas.user import AdminUserRead, AdminUserWithCode, UserCreate
from app.services.global_settings_service import global_settings_service

router = APIRouter(prefix="/admin", tags=["admin"])


def _generate_code() -> str:
    """Código de acesso curto e legível, gerado pelo servidor."""
    return secrets.token_urlsafe(9)


def _counts(db: Session, user_id: int) -> tuple[int, int]:
    char_count = db.query(func.count(Character.id)).filter(Character.user_id == user_id).scalar() or 0
    acc_count = db.query(func.count(Account.id)).filter(Account.user_id == user_id).scalar() or 0
    return char_count, acc_count


def _to_read(db: Session, user: User) -> AdminUserRead:
    char_count, acc_count = _counts(db, user.id)
    return AdminUserRead(
        id=user.id,
        name=user.login_name,
        is_active=user.is_active,
        is_admin=user.is_admin,
        created_at=user.created_at,
        character_count=char_count,
        account_count=acc_count,
    )


def _active_admin_count(db: Session, exclude_user_id: int | None = None) -> int:
    query = db.query(User).filter(User.is_admin.is_(True), User.is_active.is_(True))
    if exclude_user_id is not None:
        query = query.filter(User.id != exclude_user_id)
    return query.count()


@router.get("/users", response_model=list[AdminUserRead])
def list_users(
    db: Session = Depends(get_db),
    _: CurrentUser = Depends(require_admin_identity),
):
    rows = (
        db.query(
            User,
            func.count(Character.id.distinct()).label("character_count"),
            func.count(Account.id.distinct()).label("account_count"),
        )
        .outerjoin(Character, Character.user_id == User.id)
        .outerjoin(Account, Account.user_id == User.id)
        .group_by(User.id)
        .order_by(User.created_at.desc())
        .all()
    )
    return [
        AdminUserRead(
            id=user.id,
            name=user.login_name,
            is_active=user.is_active,
            is_admin=user.is_admin,
            created_at=user.created_at,
            character_count=char_count,
            account_count=acc_count,
        )
        for user, char_count, acc_count in rows
    ]


@router.post("/users", response_model=AdminUserWithCode, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    _: CurrentUser = Depends(require_admin_identity),
):
    name = payload.name.strip()
    exists = db.query(User).filter(func.lower(User.login_name) == name.lower()).first()
    if exists:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Já existe um acesso com esse apelido")

    code = _generate_code()
    user = User(
        login_name=name,
        hashed_password=hash_password(code),
        is_admin=payload.is_admin,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    base = _to_read(db, user)
    return AdminUserWithCode(**base.model_dump(), code=code)


@router.post("/users/{user_id}/code", response_model=AdminUserWithCode)
def regenerate_code(
    user_id: int,
    db: Session = Depends(get_db),
    _: CurrentUser = Depends(require_admin_identity),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Acesso não encontrado")
    code = _generate_code()
    user.hashed_password = hash_password(code)
    db.add(user)
    db.commit()
    db.refresh(user)
    base = _to_read(db, user)
    return AdminUserWithCode(**base.model_dump(), code=code)


@router.patch("/users/{user_id}/active", response_model=AdminUserRead)
def toggle_user_active(
    user_id: int,
    db: Session = Depends(get_db),
    current_admin: CurrentUser = Depends(require_admin_identity),
):
    if user_id == current_admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Não é possível desativar sua própria conta",
        )
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Acesso não encontrado")

    if user.is_active and user.is_admin and _active_admin_count(db, exclude_user_id=user.id) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Não é possível desativar o último administrador",
        )

    user.is_active = not user.is_active
    db.add(user)
    db.commit()
    db.refresh(user)
    return _to_read(db, user)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_admin: CurrentUser = Depends(require_admin_identity),
):
    if user_id == current_admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Não é possível apagar sua própria conta",
        )
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Acesso não encontrado")
    if user.is_admin and user.is_active and _active_admin_count(db, exclude_user_id=user.id) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Não é possível apagar o último administrador",
        )

    db.delete(user)
    db.commit()
    return None


# ── RVAs IL2CPP do agente (config global servida a todos os agentes) ───────────

class AgentRvasPayload(BaseModel):
    type_info_rvas: dict[str, int]
    method_rvas: dict[str, int] = {}


@router.get("/agent-rvas")
def get_agent_rvas(
    db: Session = Depends(get_db),
    _: CurrentUser = Depends(require_admin_identity),
):
    raw = global_settings_service.get_value(db, "agent_memory_rvas")
    if not raw:
        return {"type_info_rvas": {}, "method_rvas": {}}
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return {"type_info_rvas": {}, "method_rvas": {}}
    return {
        "type_info_rvas": parsed.get("type_info_rvas", {}) if isinstance(parsed, dict) else {},
        "method_rvas": parsed.get("method_rvas", {}) if isinstance(parsed, dict) else {},
    }


@router.put("/agent-rvas")
def put_agent_rvas(
    payload: AgentRvasPayload,
    db: Session = Depends(get_db),
    _: CurrentUser = Depends(require_admin_identity),
):
    if not payload.type_info_rvas:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="type_info_rvas não pode ser vazio",
        )
    value = json.dumps({
        "type_info_rvas": payload.type_info_rvas,
        "method_rvas": payload.method_rvas,
    })
    global_settings_service.upsert(db, "agent_memory_rvas", value)
    return {"ok": True, "detail": "RVAs do agente atualizados"}
