from pydantic import BaseModel, ConfigDict, Field


class AccountBase(BaseModel):
    login: str = Field(min_length=1, max_length=100)
    vip_ativo: bool = False
    vip_expira_em: str | None = None
    observacoes: str | None = None
    tags: str | None = None


class AccountCreate(AccountBase):
    senha: str = Field(min_length=1, max_length=255)
    email_recuperacao: str | None = None
    key: str | None = None
    keym: str | None = None


class AccountUpdate(BaseModel):
    login: str | None = Field(default=None, min_length=1, max_length=100)
    senha: str | None = Field(default=None, min_length=1, max_length=255)
    email_recuperacao: str | None = None
    key: str | None = None
    keym: str | None = None
    vip_ativo: bool | None = None
    vip_expira_em: str | None = None
    observacoes: str | None = None
    tags: str | None = None


class AccountRead(AccountBase):
    id: int
    has_senha: bool = False
    has_email_recuperacao: bool = False
    has_key: bool = False
    has_keym: bool = False

    model_config = ConfigDict(from_attributes=True)
