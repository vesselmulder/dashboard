from pydantic import BaseModel, ConfigDict, Field


class CategoryBase(BaseModel):
    nome: str = Field(min_length=1, max_length=50)
    descricao: str | None = None
    cor: str | None = None
    ativo: bool = True


class CategoryCreate(CategoryBase):
    pass


class CategoryUpdate(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=50)
    descricao: str | None = None
    cor: str | None = None
    ativo: bool | None = None


class CategoryRead(CategoryBase):
    id: int

    model_config = ConfigDict(from_attributes=True)
