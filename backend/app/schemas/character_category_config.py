from pydantic import BaseModel, ConfigDict, Field


class CharacterCategoryConfigBase(BaseModel):
    character_id: int
    category_id: int
    prioridade: int = Field(default=0, ge=0)
    status: str | None = None
    configuracoes_json: str | None = None
    observacoes: str | None = None


class CharacterCategoryConfigCreate(CharacterCategoryConfigBase):
    pass


class CharacterCategoryConfigUpdate(BaseModel):
    character_id: int | None = None
    category_id: int | None = None
    prioridade: int | None = Field(default=None, ge=0)
    status: str | None = None
    configuracoes_json: str | None = None
    observacoes: str | None = None


class CharacterCategoryConfigRead(CharacterCategoryConfigBase):
    id: int

    model_config = ConfigDict(from_attributes=True)
