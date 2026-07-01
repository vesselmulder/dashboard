from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.character import Character
from app.models.offattack_session import OffAttackSession


class OffAttackService:
    def start(self, db: Session, account_id: int, duration_hours: float, last_death_at: str | None = None, last_server: str | None = None):
        existing = (
            db.query(OffAttackSession)
            .filter(
                OffAttackSession.account_id == account_id,
                OffAttackSession.status == "active",
            )
            .first()
        )
        if existing:
            existing.status = "replaced"
            existing.ended_at = datetime.now(timezone.utc)

        session = OffAttackSession(
            account_id=account_id,
            duration_hours=duration_hours,
            status="active",
            last_known_death_at=last_death_at,
            last_server=last_server,
        )
        db.add(session)
        db.commit()
        db.refresh(session)
        return session

    def stop(self, db: Session, account_id: int):
        session = (
            db.query(OffAttackSession)
            .filter(
                OffAttackSession.account_id == account_id,
                OffAttackSession.status == "active",
            )
            .first()
        )
        if not session:
            return None

        session.status = "stopped"
        session.ended_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(session)
        return session

    def expire(self, db: Session, account_id: int):
        """Marca a sessao ativa da conta como expirada (forca o relog pelo agente)."""
        session = (
            db.query(OffAttackSession)
            .filter(
                OffAttackSession.account_id == account_id,
                OffAttackSession.status == "active",
            )
            .first()
        )
        if not session:
            return None

        session.status = "expired"
        session.ended_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(session)
        return session

    def _active_sessions_for_user(self, db: Session, user_id: int):
        return (
            db.query(OffAttackSession)
            .join(Account, OffAttackSession.account_id == Account.id)
            .filter(OffAttackSession.status == "active", Account.user_id == user_id)
            .all()
        )

    def reset_all(self, db: Session, user_id: int) -> int:
        """Reinicia o timer de TODAS as sessoes ativas do usuario (mesma duracao)."""
        now = datetime.now(timezone.utc)
        sessions = self._active_sessions_for_user(db, user_id)
        for session in sessions:
            session.status = "replaced"
            session.ended_at = now
            db.add(
                OffAttackSession(
                    account_id=session.account_id,
                    duration_hours=session.duration_hours,
                    status="active",
                    last_server=session.last_server,
                )
            )
        db.commit()
        return len(sessions)

    def expire_all(self, db: Session, user_id: int) -> int:
        """Expira TODAS as sessoes ativas do usuario (forca o relog pelo agente)."""
        now = datetime.now(timezone.utc)
        sessions = self._active_sessions_for_user(db, user_id)
        for session in sessions:
            session.status = "expired"
            session.ended_at = now
        db.commit()
        return len(sessions)

    def get_active_sessions(self, db: Session, user_id: int):
        now = datetime.now(timezone.utc)
        has_changes = False

        sessions = (
            db.query(OffAttackSession, Account, Character)
            .join(Account, OffAttackSession.account_id == Account.id)
            .join(Character, Character.account_id == Account.id)
            .filter(OffAttackSession.status == "active", Account.user_id == user_id)
            .order_by(OffAttackSession.started_at.asc())
            .all()
        )

        result = []
        for oa_session, account, character in sessions:
            started = oa_session.started_at
            if isinstance(started, str):
                started = datetime.fromisoformat(started)
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)

            elapsed = (now - started).total_seconds()
            total = oa_session.duration_hours * 3600
            remaining = max(0, total - elapsed)
            progress = min(100.0, (elapsed / total) * 100) if total > 0 else 100.0

            if remaining <= 0:
                oa_session.status = "expired"
                oa_session.ended_at = now
                has_changes = True

            result.append({
                "id": oa_session.id,
                "account_id": account.id,
                "login": account.login,
                "nome": character.nome,
                "duration_hours": oa_session.duration_hours,
                "status": oa_session.status,
                "started_at": oa_session.started_at.isoformat() if hasattr(oa_session.started_at, "isoformat") else str(oa_session.started_at),
                "ended_at": oa_session.ended_at.isoformat() if oa_session.ended_at and hasattr(oa_session.ended_at, "isoformat") else None,
                "remaining_seconds": remaining,
                "progress_pct": round(progress, 1),
                "last_server": oa_session.last_server,
                "map_name": None,
                "coordinate": None,
                "online": None,
            })

        if has_changes:
            db.commit()

        return {"sessions": result}

    def check_status(
        self,
        db: Session,
        live_rows: list[dict],
        default_duration: float = 12.0,
        user_id: int | None = None,
        relog_account_ids: set[int] | None = None,
    ):
        now = datetime.now(timezone.utc)
        relog_account_ids = relog_account_ids or set()

        active_query = db.query(OffAttackSession)
        latest_query = db.query(OffAttackSession)
        if user_id is not None:
            active_query = active_query.join(Account, OffAttackSession.account_id == Account.id).filter(Account.user_id == user_id)
            latest_query = latest_query.join(Account, OffAttackSession.account_id == Account.id).filter(Account.user_id == user_id)

        active_sessions = active_query.filter(OffAttackSession.status == "active").all()
        latest_sessions = (
            latest_query
            .order_by(OffAttackSession.account_id.asc(), OffAttackSession.started_at.desc())
            .all()
        )

        # Override de duracao por conta (None = usa default_duration do usuario).
        dur_query = db.query(Account.id, Account.offattack_duration_hours)
        if user_id is not None:
            dur_query = dur_query.filter(Account.user_id == user_id)
        account_durations: dict[int, float | None] = {aid: dur for aid, dur in dur_query.all()}

        def _duration_for(account_id) -> float:
            override = account_durations.get(account_id)
            return float(override) if override else default_duration

        session_map = {s.account_id: s for s in active_sessions}
        latest_session_map: dict[int, OffAttackSession] = {}
        for session in latest_sessions:
            if session.account_id not in latest_session_map:
                latest_session_map[session.account_id] = session

        for row in live_rows:
            account_id = row.get("account_id")
            is_online = row.get("online")
            oa = session_map.get(account_id)

            if oa:
                # Atualiza servidor sempre que tiver info nova
                live_server = row.get("server")
                if live_server and oa.last_server != live_server:
                    oa.last_server = live_server

                # Relog rápido detectado → reiniciar timer com mesma duração
                if account_id in relog_account_ids:
                    oa.status = "replaced"
                    oa.ended_at = now
                    new_oa = OffAttackSession(
                        account_id=account_id,
                        duration_hours=oa.duration_hours,
                        status="active",
                        last_server=live_server or oa.last_server,
                    )
                    db.add(new_oa)
                    total = oa.duration_hours * 3600
                    row["offattack_active"] = True
                    row["offattack_remaining"] = total
                    row["offattack_status"] = "active"
                    row["offattack_duration_hours"] = oa.duration_hours
                    continue

                started = oa.started_at
                if isinstance(started, str):
                    started = datetime.fromisoformat(started)
                if started.tzinfo is None:
                    started = started.replace(tzinfo=timezone.utc)

                elapsed = (now - started).total_seconds()
                total = oa.duration_hours * 3600
                remaining = max(0, total - elapsed)

                if remaining <= 0:
                    oa.status = "expired"
                    oa.ended_at = now
                    row["offattack_active"] = True
                    row["offattack_remaining"] = 0
                    row["offattack_status"] = "expired"
                    row["offattack_duration_hours"] = oa.duration_hours
                    continue

                if is_online is False:
                    oa.status = "offline"
                    oa.ended_at = now
                    row["offattack_active"] = False
                    row["offattack_remaining"] = None
                    row["offattack_status"] = None
                    continue

                row["offattack_active"] = True
                row["offattack_remaining"] = remaining
                row["offattack_status"] = "active"
                row["offattack_duration_hours"] = oa.duration_hours
            else:
                latest = latest_session_map.get(account_id)

                if is_online is True:
                    # Se expirou e ainda nao houve ciclo offline->online, permanece expirado.
                    if latest and latest.status == "expired":
                        row["offattack_active"] = True
                        row["offattack_remaining"] = 0
                        row["offattack_status"] = "expired"
                        row["offattack_duration_hours"] = latest.duration_hours
                        continue

                    should_start_new = latest is None or latest.status == "offline"

                    if should_start_new:
                        duration = _duration_for(account_id)
                        new_session = OffAttackSession(
                            account_id=account_id,
                            duration_hours=duration,
                            status="active",
                            last_server=row.get("server"),
                        )
                        db.add(new_session)

                        total = duration * 3600
                        row["offattack_active"] = True
                        row["offattack_remaining"] = total
                        row["offattack_status"] = "active"
                        row["offattack_duration_hours"] = duration
                    else:
                        row["offattack_active"] = False
                        row["offattack_remaining"] = None
                        row["offattack_status"] = None
                else:
                    # Quando estiver offline apos expirado, marca como offline para
                    # liberar o proximo auto-start ao voltar online.
                    if latest and latest.status == "expired":
                        latest.status = "offline"

                    row["offattack_active"] = False
                    row["offattack_remaining"] = None
                    row["offattack_status"] = None

        db.commit()


offattack_service = OffAttackService()
