from typing import Literal

from pydantic import BaseModel


class EventScheduleItem(BaseModel):
    day: int
    time: str


class DailyEventRead(BaseModel):
    name: str
    type: Literal["daily"]
    times: list[str]


class WeeklyEventRead(BaseModel):
    name: str
    type: Literal["weekly"]
    schedule: list[EventScheduleItem]


class RespawnEventRead(BaseModel):
    name: str
    type: Literal["respawn"]
    respawn: str


class EventsScheduleRead(BaseModel):
    source: str
    synced_at: str
    server_now: str
    server_utc_offset_hours: int
    events: list[DailyEventRead | WeeklyEventRead | RespawnEventRead]
