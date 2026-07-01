from pydantic import BaseModel, ConfigDict, Field


class SettingBase(BaseModel):
    chave: str = Field(min_length=1, max_length=100)
    valor: str | None = None


class SettingUpsert(BaseModel):
    valor: str | None = None


class SettingBulkUpdate(BaseModel):
    entries: dict[str, str | None]


class SettingRead(SettingBase):
    id: int

    model_config = ConfigDict(from_attributes=True)