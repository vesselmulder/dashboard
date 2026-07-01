import ast
import re
from datetime import datetime, timezone
from time import monotonic

import httpx

from app.core.config import (
    MEGAMU_EVENTS_CACHE_SECONDS,
    MEGAMU_EVENTS_URL,
    MEGAMU_EVENTS_UTC_OFFSET_HOURS,
)


class EventsService:
    def __init__(self) -> None:
        self._cache: tuple[float, dict] | None = None

    async def get_schedule(self) -> dict:
        if self._cache:
            cached_at, payload = self._cache
            if monotonic() - cached_at <= MEGAMU_EVENTS_CACHE_SECONDS:
                return self._with_server_now(payload)

        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            response = await client.get(MEGAMU_EVENTS_URL, headers={"User-Agent": "Mozilla/5.0"})
            response.raise_for_status()

        events = self._parse_events_js(response.text)
        payload = {
            "source": MEGAMU_EVENTS_URL,
            "synced_at": datetime.now(timezone.utc).isoformat(),
            "server_utc_offset_hours": MEGAMU_EVENTS_UTC_OFFSET_HOURS,
            "events": events,
        }
        self._cache = (monotonic(), payload)
        return self._with_server_now(payload)

    def _with_server_now(self, payload: dict) -> dict:
        return {
            **payload,
            "server_now": datetime.now(timezone.utc).isoformat(),
        }

    def _parse_events_js(self, source: str) -> list[dict]:
        base_events = self._extract_js_array(source, "eventsTime")
        extra_events = self._extract_js_array(source, "eventsTime2", required=False)

        raw_events = self._generate_ice_temple_events()
        raw_events.extend(self._generate_illusion_events())
        raw_events.extend(base_events)
        raw_events.extend(extra_events)

        return [event for event in (self._normalize_event(row) for row in raw_events) if event]

    def _extract_js_array(self, source: str, variable_name: str, *, required: bool = True) -> list:
        match = re.search(rf"\bvar\s+{re.escape(variable_name)}\s*=", source)
        if not match:
            if required:
                raise ValueError(f"Variavel {variable_name} nao encontrada em events.js")
            return []

        start = source.find("[", match.end())
        if start < 0:
            raise ValueError(f"Array {variable_name} nao encontrado em events.js")

        end = self._find_matching_bracket(source, start)
        array_text = self._strip_js_comments(source[start:end + 1])
        return ast.literal_eval(array_text)

    def _find_matching_bracket(self, source: str, start: int) -> int:
        depth = 0
        quote: str | None = None
        escape = False

        for index in range(start, len(source)):
            char = source[index]

            if quote:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == quote:
                    quote = None
                continue

            if char in {"'", '"'}:
                quote = char
            elif char == "[":
                depth += 1
            elif char == "]":
                depth -= 1
                if depth == 0:
                    return index

        raise ValueError("Array JS sem fechamento")

    def _strip_js_comments(self, text: str) -> str:
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        text = re.sub(r"^\s*//.*$", "", text, flags=re.M)
        return text

    def _normalize_event(self, row: list) -> dict | None:
        if not isinstance(row, list) or len(row) < 2:
            return None

        name = str(row[0]).strip()
        if not name:
            return None

        if len(row) == 2 and isinstance(row[1], list):
            return {
                "name": name,
                "type": "daily",
                "times": [self._normalize_time(value) for value in row[1]],
            }

        if len(row) == 2 and isinstance(row[1], str):
            return {
                "name": name,
                "type": "respawn",
                "respawn": row[1],
            }

        if len(row) >= 3 and isinstance(row[1], list) and isinstance(row[2], list):
            schedule = []
            for day, time in zip(row[1], row[2]):
                schedule.append({
                    "day": int(day),
                    "time": self._normalize_time(time),
                })
            return {
                "name": name,
                "type": "weekly",
                "schedule": schedule,
            }

        return None

    def _normalize_time(self, value) -> str:
        hour, minute = str(value).split(":", 1)
        return f"{int(hour):02d}:{int(minute):02d}"

    def _generate_illusion_events(self) -> list[list]:
        ranks = [[f"Illusion [Rank {rank}]", [], []] for rank in range(1, 6)]
        for event_index in range(1, 7 * 72 + 1):
            hour = ((event_index - 1) // 3) % 24
            minute = ((event_index - 1) % 3) * 20 + 10
            day = ((event_index - 1) // 72) + 1
            rank = ((event_index - 1) % 5) + 1
            ranks[rank - 1][1].append(day)
            ranks[rank - 1][2].append(f"{hour}:{minute}")
        return ranks

    def _generate_ice_temple_events(self) -> list[list]:
        ranks = [[f"Ice Temple [Rank {rank}]", [], []] for rank in range(1, 6)]
        for event_index in range(1, 7 * 36 + 1):
            hour = ((event_index - 1) * 40 // 60) % 24
            minute = ((event_index - 1) * 40) % 60 + 10
            day = ((event_index - 1) * 40 + 10) // (24 * 60) + 1
            rank = ((event_index + 1) * 2) % 5 + 1
            ranks[rank - 1][1].append(day)
            ranks[rank - 1][2].append(f"{hour}:{minute}")
        return ranks


events_service = EventsService()
