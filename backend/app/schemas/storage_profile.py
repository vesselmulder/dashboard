from pydantic import BaseModel, ConfigDict, Field


class StorageProfileBase(BaseModel):
    character_id: int
    tipo_armazenamento: str | None = Field(default=None, max_length=100)
    categoria_item: str | None = Field(default=None, max_length=100)
    subcategoria_item: str | None = Field(default=None, max_length=100)
    lotacao_estimada: int | None = Field(default=None, ge=0)
    ultima_movimentacao: str | None = Field(default=None, max_length=50)
    regra_destino: str | None = None
    observacoes: str | None = None


class StorageProfileCreate(StorageProfileBase):
    pass


class StorageProfileUpdate(BaseModel):
    character_id: int | None = None
    tipo_armazenamento: str | None = Field(default=None, max_length=100)
    categoria_item: str | None = Field(default=None, max_length=100)
    subcategoria_item: str | None = Field(default=None, max_length=100)
    lotacao_estimada: int | None = Field(default=None, ge=0)
    ultima_movimentacao: str | None = Field(default=None, max_length=50)
    regra_destino: str | None = None
    observacoes: str | None = None


class StorageProfileRead(StorageProfileBase):
    id: int
    character_nome: str
    account_login: str
    character_classe: str

    model_config = ConfigDict(from_attributes=True)