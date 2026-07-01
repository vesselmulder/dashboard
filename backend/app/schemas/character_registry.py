from pydantic import BaseModel, ConfigDict, Field


# Secrets (senha/key/keym/email_recuperacao) NAO sao mais editados pelo site:
# a senha fica no agente (DPAPI local) e as keys sao sincronizadas do config.ini
# pelo agente (/agent/config). O site edita apenas metadados.
class CharacterRegistryBase(BaseModel):
    login: str = Field(min_length=1, max_length=100)
    vip_ativo: bool = False
    vip_expira_em: str | None = None
    account_observacoes: str | None = None
    tags: str | None = None
    nome: str = Field(min_length=1, max_length=100)
    classe: str = Field(min_length=1, max_length=50)
    resets: int = Field(default=0, ge=0)
    level: int = Field(default=1, ge=1)
    master_level: int = Field(default=0, ge=0)
    ruud: int = Field(default=0, ge=0)
    status_geral: str | None = None
    santa_group: int | None = Field(default=None, ge=1, le=99)
    character_observacoes: str | None = None
    offattack_duration_hours: float | None = Field(default=None, gt=0, le=24)


class CharacterRegistryCreate(CharacterRegistryBase):
    pass


class CharacterRegistryUpdate(BaseModel):
    login: str | None = Field(default=None, min_length=1, max_length=100)
    vip_ativo: bool | None = None
    vip_expira_em: str | None = None
    account_observacoes: str | None = None
    tags: str | None = None
    nome: str | None = Field(default=None, min_length=1, max_length=100)
    classe: str | None = Field(default=None, min_length=1, max_length=50)
    resets: int | None = Field(default=None, ge=0)
    level: int | None = Field(default=None, ge=1)
    master_level: int | None = Field(default=None, ge=0)
    ruud: int | None = Field(default=None, ge=0)
    status_geral: str | None = None
    santa_group: int | None = Field(default=None, ge=1, le=99)
    character_observacoes: str | None = None
    offattack_duration_hours: float | None = Field(default=None, gt=0, le=24)


class CharacterRegistryRead(CharacterRegistryBase):
    account_id: int
    character_id: int
    has_senha: bool = False
    has_key: bool = False
    has_keym: bool = False
    has_email_recuperacao: bool = False

    model_config = ConfigDict(from_attributes=True)


class CharacterRegistrySyncRead(BaseModel):
    synced_at: str
    updated: list[str]
    skipped: list[str]
    error: str | None = None
