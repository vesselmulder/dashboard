from fastapi import APIRouter, Body, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity, get_current_user
from app.core.rate_limit import rate_limit_key, rate_limiter
from app.core.security import create_sse_token
from app.models.user import User
from app.schemas.user import RefreshTokenRequest, TokenRead, UserLogin, UserRead
from app.services import auth_service


class ChangeCodeRequest(BaseModel):
    current_code: str = Field(min_length=1)
    new_code: str = Field(min_length=6, max_length=128)

router = APIRouter(prefix="/auth", tags=["auth"])


# ── Login por código ──────────────────────────────────────────────────────────
# Não há auto-cadastro: os acessos (apelido + código) são criados pelo dono no
# painel de administração (ver routes/admin.py).

@router.post("/login", response_model=TokenRead)
def login(
    payload: UserLogin,
    request: Request,
    db: Session = Depends(get_db),
):
    rate_limiter.check(
        rate_limit_key(request, "login", payload.name),
        limit=10,
        window_seconds=15 * 60,
    )
    return auth_service.login(
        db,
        payload.name,
        payload.code,
        user_agent=request.headers.get("user-agent"),
    )


@router.post("/spawn-session", response_model=TokenRead)
def spawn_session(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Emite uma sessão independente para o usuário já autenticado (sem código).

    O agente usa para cunhar a sessão do orquestrador (subprocesso) a partir da
    sessão viva da GUI, sem reapresentar o código.
    """
    rate_limiter.check(
        rate_limit_key(request, "spawn_session", str(current_user.id)),
        limit=30,
        window_seconds=15 * 60,
    )
    return auth_service.issue_tokens_for_user(
        db, current_user, user_agent=request.headers.get("user-agent")
    )


@router.post("/refresh", response_model=TokenRead)
def refresh(
    request: Request,
    payload: RefreshTokenRequest = Body(...),
    db: Session = Depends(get_db),
):
    rate_limiter.check(
        rate_limit_key(request, "refresh"),
        limit=30,
        window_seconds=15 * 60,
    )
    return auth_service.refresh(db, payload.refresh_token, user_agent=request.headers.get("user-agent"))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    payload: RefreshTokenRequest | None = Body(default=None),
    db: Session = Depends(get_db),
):
    if payload and payload.refresh_token:
        auth_service.revoke_refresh_token(db, payload.refresh_token)
    return None


# ── Endpoints compartilhados ──────────────────────────────────────────────────

@router.get("/me", response_model=UserRead)
def me(current_user: User = Depends(get_current_user)):
    return UserRead(
        id=current_user.id,
        name=current_user.login_name,
        is_active=current_user.is_active,
        is_admin=current_user.is_admin,
        created_at=current_user.created_at,
    )


@router.post("/sse-token")
def sse_token(current_user: CurrentUser = Depends(get_current_identity)):
    """Token de curta duração (60s) para conexões SSE."""
    return {"token": create_sse_token(current_user.id)}


@router.post("/change-code", status_code=status.HTTP_204_NO_CONTENT)
def change_code(
    payload: ChangeCodeRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    """Usuário troca o próprio código (verifica o atual). Revoga sessões ativas."""
    rate_limiter.check(
        rate_limit_key(request, "change_code", str(current_user.id)),
        limit=10,
        window_seconds=15 * 60,
    )
    auth_service.change_code(db, current_user.id, payload.current_code, payload.new_code)
    return None
