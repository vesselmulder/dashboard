from pydantic import BaseModel, Field


class OffAttackStart(BaseModel):
    # None = usa override da conta -> setting do usuario -> 12h.
    duration_hours: float | None = Field(default=None, gt=0, le=24)
    server: str | None = None


class OffAttackSessionRead(BaseModel):
    id: int
    account_id: int
    login: str
    nome: str
    duration_hours: float
    status: str
    started_at: str
    ended_at: str | None = None
    remaining_seconds: float
    progress_pct: float
    last_server: str | None = None
    map_name: str | None = None
    coordinate: str | None = None
    online: bool | None = None


class OffAttackActiveList(BaseModel):
    sessions: list[OffAttackSessionRead] = []
