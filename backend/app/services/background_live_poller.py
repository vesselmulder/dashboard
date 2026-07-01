"""Background poller que roda independente de clientes SSE conectados.

Garante que transições de status e notificações Telegram aconteçam
mesmo quando ninguém está com o site aberto.
"""

import asyncio
import logging
import os

logger = logging.getLogger(__name__)

# Intervalo entre re-scans da lista de usuários ativos (em segundos).
USER_REFRESH_INTERVAL_SECONDS = 60

# Intervalo entre polls de cada usuário no background. Maior que o SSE
# (5s) porque aqui o objetivo é só disparar Telegram quando ninguém está
# com o site aberto — não precisa ser tão rápido.
BACKGROUND_POLL_INTERVAL_SECONDS = int(
    os.environ.get("BACKGROUND_POLL_INTERVAL_SECONDS", "15")
)


class BackgroundLivePoller:
    def __init__(self) -> None:
        self._tasks: dict[int, asyncio.Task] = {}
        self._supervisor: asyncio.Task | None = None
        self._stopping = False

    async def start(self) -> None:
        if self._supervisor and not self._supervisor.done():
            return
        self._stopping = False
        self._supervisor = asyncio.create_task(self._supervise())
        logger.info("BackgroundLivePoller iniciado")

    async def stop(self) -> None:
        self._stopping = True
        if self._supervisor:
            self._supervisor.cancel()
        for task in self._tasks.values():
            task.cancel()
        self._tasks.clear()
        logger.info("BackgroundLivePoller parado")

    async def _supervise(self) -> None:
        while not self._stopping:
            try:
                user_ids = await asyncio.get_running_loop().run_in_executor(
                    None, self._fetch_active_user_ids
                )
                self._sync_user_tasks(set(user_ids))
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Erro no supervisor do BackgroundLivePoller")

            try:
                await asyncio.sleep(USER_REFRESH_INTERVAL_SECONDS)
            except asyncio.CancelledError:
                break

    def _fetch_active_user_ids(self) -> list[int]:
        """Retorna ids de usuários ativos com pelo menos um personagem."""
        from app.core.database import SessionLocal
        from app.models.character import Character
        from app.models.user import User

        db = SessionLocal()
        try:
            rows = (
                db.query(Character.user_id)
                .join(User, User.id == Character.user_id)
                .filter(User.is_active.is_(True))
                .distinct()
                .all()
            )
            return [row[0] for row in rows if row[0] is not None]
        finally:
            db.close()

    def _sync_user_tasks(self, desired: set[int]) -> None:
        # Cancela tasks de usuários que sumiram
        for user_id in list(self._tasks.keys()):
            if user_id not in desired:
                task = self._tasks.pop(user_id, None)
                if task:
                    task.cancel()

        # Cria tasks para novos usuários
        for user_id in desired:
            existing = self._tasks.get(user_id)
            if existing and not existing.done():
                continue
            self._tasks[user_id] = asyncio.create_task(self._poll_user(user_id))

    async def _poll_user(self, user_id: int) -> None:
        from app.core.database import SessionLocal
        from app.services.dashboard_service import dashboard_service
        from app.services.live_poller import live_poller

        loop = asyncio.get_running_loop()

        while not self._stopping:
            try:
                # Se o usuário tem clientes SSE ativos, o LivePoller já está
                # cuidando do polling. Pular para evitar dobrar conexões DB
                # e requests externos ao megamu.net.
                if live_poller._subscribers.get(user_id):
                    pass
                else:
                    def _fetch():
                        db = SessionLocal()
                        try:
                            # get_live() já cuida de transições de status e
                            # dispatch do Telegram internamente.
                            dashboard_service.get_live(db, user_id)
                        finally:
                            db.close()

                    await loop.run_in_executor(None, _fetch)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception(
                    "Erro no background poll para user_id=%s", user_id
                )

            try:
                await asyncio.sleep(BACKGROUND_POLL_INTERVAL_SECONDS)
            except asyncio.CancelledError:
                break


background_live_poller = BackgroundLivePoller()
