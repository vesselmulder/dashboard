import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from jose import JWTError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import REFRESH_TOKEN_EXPIRE_DAYS
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.refresh_session import RefreshSession
from app.models.user import User
from app.schemas.user import TokenRead, UserLogin

# Hash fixo para garantir tempo de resposta constante mesmo quando o usuário não existe,
# impedindo enumeração de e-mails por timing attack.
_DUMMY_HASH = hash_password("__dummy_password_for_timing_safety__")


def login(db: Session, name: str, code: str, user_agent: str | None = None) -> TokenRead:
    user = db.query(User).filter(func.lower(User.login_name) == name.strip().lower()).first()
    if user:
        code_matches = verify_password(code, user.hashed_password)
    else:
        verify_password(code, _DUMMY_HASH)
        code_matches = False

    if not user or not code_matches:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Apelido ou código incorretos",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso desativado",
        )
    return _issue_tokens(db, user, user_agent=user_agent)


def refresh(db: Session, refresh_token: str, user_agent: str | None = None) -> TokenRead:
    try:
        payload = decode_token(refresh_token)
        if payload.get("type") != "refresh":
            raise ValueError
        user_id = int(payload["sub"])
        refresh_jti = str(payload["jti"])
    except (JWTError, KeyError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token invalido",
        )

    now = datetime.now(timezone.utc)
    session = (
        db.query(RefreshSession)
        .filter(
            RefreshSession.user_id == user_id,
            RefreshSession.refresh_jti == refresh_jti,
            RefreshSession.revoked_at.is_(None),
            RefreshSession.expires_at > now,
        )
        .first()
    )
    if not session:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token invalido",
        )

    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario nao encontrado",
        )

    session.revoked_at = now
    db.add(session)
    return _issue_tokens(db, user, user_agent=user_agent)


def revoke_refresh_token(db: Session, refresh_token: str) -> None:
    try:
        payload = decode_token(refresh_token)
        if payload.get("type") != "refresh":
            return
        user_id = int(payload["sub"])
        refresh_jti = str(payload["jti"])
    except (JWTError, KeyError, ValueError):
        return

    session = (
        db.query(RefreshSession)
        .filter(
            RefreshSession.user_id == user_id,
            RefreshSession.refresh_jti == refresh_jti,
            RefreshSession.revoked_at.is_(None),
        )
        .first()
    )
    if session:
        session.revoked_at = datetime.now(timezone.utc)
        db.add(session)
        db.commit()


def change_code(db: Session, user_id: int, current_code: str, new_code: str) -> None:
    """Troca o codigo do proprio usuario. Verifica o atual e revoga sessoes ativas.

    Após a troca, o codigo antigo (gerado pelo admin) deixa de funcionar — dando ao
    usuario a garantia de que o dono nao acessa mais a conta dele com o codigo inicial.
    """
    new_code = (new_code or "").strip()
    if len(new_code) < 6:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="O novo código deve ter pelo menos 6 caracteres",
        )

    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuário inválido")
    if not verify_password(current_code, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Código atual incorreto")

    user.hashed_password = hash_password(new_code)
    db.add(user)

    # Revoga todas as refresh sessions ativas (forca novo login nos outros dispositivos).
    now = datetime.now(timezone.utc)
    db.query(RefreshSession).filter(
        RefreshSession.user_id == user_id,
        RefreshSession.revoked_at.is_(None),
    ).update({RefreshSession.revoked_at: now})
    db.commit()


def issue_tokens_for_user(db: Session, user: User, user_agent: str | None = None) -> TokenRead:
    """Emite uma nova sessão (par access+refresh) para um usuário já autenticado.

    Usado para cunhar uma sessão independente sem reapresentar o código — ex.: o
    agente cria uma segunda RefreshSession para o subprocesso do orquestrador a
    partir da sessão viva da GUI.
    """
    return _issue_tokens(db, user, user_agent=user_agent)


def _issue_tokens(db: Session, user: User, user_agent: str | None = None) -> TokenRead:
    now = datetime.now(timezone.utc)
    refresh_jti = secrets.token_urlsafe(32)
    session = RefreshSession(
        user_id=user.id,
        refresh_jti=refresh_jti,
        user_agent=(user_agent or "")[:255] or None,
        created_at=now,
        expires_at=now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(session)
    db.commit()

    data = {"sub": str(user.id)}
    return TokenRead(
        access_token=create_access_token(data),
        refresh_token=create_refresh_token(data, refresh_jti),
    )
