"""Per-user async poller para SSE multi-tenant."""

import asyncio
import logging
from collections import defaultdict

from app.core.config import LIVE_POLL_INTERVAL_SECONDS

POLL_INTERVAL_SECONDS = LIVE_POLL_INTERVAL_SECONDS
logger = logging.getLogger(__name__)


class LivePoller:
    def __init__(self) -> None:
        self._subscribers: dict[int, set[asyncio.Queue]] = defaultdict(set)
        self._tasks: dict[int, asyncio.Task] = {}
        self._last_snapshots: dict[int, dict] = {}
        self._lock = asyncio.Lock()

    def _has_changed(self, old: dict | None, new: dict) -> bool:
        if old is None:
            return True

        for key in (
            "synced_at",
            "dashboard_status",
            "cache_status",
            "megamu_error",
            "agent_status",
            "agent_online",
            "agent_last_seen_at",
            "agent_config_synced_at",
        ):
            if old.get(key) != new.get(key):
                return True

        old_rows = old.get("rows", [])
        new_rows = new.get("rows", [])

        if len(old_rows) != len(new_rows):
            return True

        for old_row, new_row in zip(old_rows, new_rows):
            for key in (
                "online", "server", "map_name", "coordinate",
                "telemetry_status", "statistic_offline_count",
                "resets", "offattack_status", "offattack_remaining",
                "character_id",
            ):
                if old_row.get(key) != new_row.get(key):
                    return True

        return False

    async def subscribe(self, user_id: int) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=32)
        async with self._lock:
            self._subscribers[user_id].add(queue)
            if user_id not in self._tasks or self._tasks[user_id].done():
                self._tasks[user_id] = asyncio.create_task(self._poll_user(user_id))

            snapshot = self._last_snapshots.get(user_id)
            if snapshot is not None:
                self._put_latest(queue, snapshot)

        return queue

    async def unsubscribe(self, user_id: int, queue: asyncio.Queue) -> None:
        async with self._lock:
            queues = self._subscribers.get(user_id)
            if not queues:
                return

            queues.discard(queue)
            if queues:
                return

            self._subscribers.pop(user_id, None)
            self._last_snapshots.pop(user_id, None)
            task = self._tasks.pop(user_id, None)
            if task:
                task.cancel()

    async def _poll_user(self, user_id: int) -> None:
        from app.core.database import SessionLocal
        from app.services.dashboard_service import dashboard_service

        loop = asyncio.get_running_loop()

        while True:
            try:
                def _fetch():
                    db = SessionLocal()
                    try:
                        return dashboard_service.get_live(db, user_id)
                    finally:
                        db.close()

                snapshot = await loop.run_in_executor(None, _fetch)
                old_snapshot = self._last_snapshots.get(user_id)

                if self._has_changed(old_snapshot, snapshot):
                    self._last_snapshots[user_id] = snapshot
                    await self._broadcast(user_id, snapshot)

            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Erro no poll SSE para user_id=%s", user_id)

            try:
                await asyncio.sleep(POLL_INTERVAL_SECONDS)
            except asyncio.CancelledError:
                break

    async def _broadcast(self, user_id: int, snapshot: dict) -> None:
        async with self._lock:
            queues = list(self._subscribers.get(user_id, set()))

        for queue in queues:
            self._put_latest(queue, snapshot)

    def _put_latest(self, queue: asyncio.Queue, snapshot: dict) -> None:
        try:
            queue.put_nowait(snapshot)
        except asyncio.QueueFull:
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                queue.put_nowait(snapshot)
            except asyncio.QueueFull:
                pass


live_poller = LivePoller()
