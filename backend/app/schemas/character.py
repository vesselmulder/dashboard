from pydantic import BaseModel, ConfigDict, Field


class CharacterBase(BaseModel):
    account_id: int
    nome: str = Field(min_length=1, max_length=100)
    classe: str = Field(min_length=1, max_length=50)
    resets: int = Field(default=0, ge=0)
    level: int = Field(default=1, ge=1)
    master_level: int = Field(default=0, ge=0)
    ruud: int = Field(default=0, ge=0)
    status_geral: str | None = None
    santa_group: int | None = Field(default=None, ge=1, le=99)
    observacoes: str | None = None


class CharacterCreate(CharacterBase):
    pass


class CharacterUpdate(BaseModel):
    account_id: int | None = None
    nome: str | None = Field(default=None, min_length=1, max_length=100)
    classe: str | None = Field(default=None, min_length=1, max_length=50)
    resets: int | None = Field(default=None, ge=0)
    level: int | None = Field(default=None, ge=1)
    master_level: int | None = Field(default=None, ge=0)
    ruud: int | None = Field(default=None, ge=0)
    status_geral: str | None = None
    santa_group: int | None = Field(default=None, ge=1, le=99)
    observacoes: str | None = None


class CharacterRead(CharacterBase):
    id: int

    model_config = ConfigDict(from_attributes=True)
