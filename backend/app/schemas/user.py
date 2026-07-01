from datetime import datetime

from pydantic import BaseModel, Field


class UserRead(BaseModel):
    id: int
    name: str | None = None
    is_active: bool
    is_admin: bool
    created_at: datetime


class UserLogin(BaseModel):
    """Login por apelido + código (gerado pelo dono)."""
    name: str
    code: str


class TokenRead(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class UserCreate(BaseModel):
    """Criação de acesso pelo administrador. O código é gerado no servidor."""
    name: str = Field(min_length=1, max_length=255)
    is_admin: bool = False


class AdminUserRead(BaseModel):
    id: int
    name: str | None = None
    is_active: bool
    is_admin: bool
    created_at: datetime
    character_count: int
    account_count: int


class AdminUserWithCode(AdminUserRead):
    """Retornado ao criar/regenerar — inclui o código em texto (mostrado uma vez)."""
    code: str
