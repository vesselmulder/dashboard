from dataclasses import dataclass

from fastapi import Depends, HTTPException, Query, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.core.security import decode_token
from app.models.user import User


@dataclass(frozen=True)
class CurrentUser:
    id: int
    is_admin: bool


oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


def _resolve_user(token: str, db: Session) -> User:
    try:
        payload = decode_token(token)
        user_id = int(payload["sub"])
        token_type = payload.get("type")
    except (JWTError, KeyError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido")

    if token_type not in ("access", "sse"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido")

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuário não encontrado")
    return user


def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token ausente")
    return _resolve_user(token, db)


def get_current_user_sse(
    token: str | None = Query(default=None, alias="token"),
) -> User:
    """Resolve a identidade SSE usando uma sessão de DB efêmera.

    NÃO usa Depends(get_db) porque FastAPI mantém o ciclo de vida da
    dependência ativo durante toda a duração do StreamingResponse.
    Isso prendia uma conexão do pool por cliente SSE conectado, esgotando
    o pool quando havia poucos clientes simultâneos.

    Aqui abrimos uma sessão curta apenas para autenticar e fechamos antes
    do stream começar — o LivePoller usa sessões próprias por ciclo.
    """
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token ausente")
    db = SessionLocal()
    try:
        user = _resolve_user(token, db)
        db.expunge(user)
        return user
    finally:
        db.close()


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso restrito")
    return current_user


def get_current_identity(
    user: User = Depends(get_current_user),
) -> CurrentUser:
    return CurrentUser(id=user.id, is_admin=user.is_admin)


def get_current_identity_sse(
    user: User = Depends(get_current_user_sse),
) -> CurrentUser:
    return CurrentUser(id=user.id, is_admin=user.is_admin)


def require_admin_identity(
    identity: CurrentUser = Depends(get_current_identity),
) -> CurrentUser:
    if not identity.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso restrito")
    return identity
