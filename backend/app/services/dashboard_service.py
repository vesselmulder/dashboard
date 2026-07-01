import json
import logging
import copy
import os
import threading
from datetime import datetime, timezone
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import (
    AGENT_ONLINE_SECONDS,
    MEGAMU_CONFIG_FILE,
    MEGAMU_DASHBOARD_URL,
    MEGAMU_DASHBOARD_TIMEOUT_SECONDS,
    MEGAMU_DASHBOARD_VERSION,
    MEGAMU_LIVE_CACHE_SECONDS,
    MEGAMU_LIVE_STALE_SECONDS,
    SERVER_DASHBOARD_FETCH_ENABLED,
)
from app.models.account import Account
from app.models.agent_live_snapshot import AgentLiveSnapshot
from app.models.agent_status import AgentStatus
from app.models.alert import Alert
from app.models.category import Category
from app.models.character import Character
from app.models.character_category_config import CharacterCategoryConfig
from app.models.character_status_transition import CharacterStatusTransition
from app.models.farm_session import FarmSession
from app.models.hunt_session import HuntSession
from app.models.storage_profile import StorageProfile
from app.models.up_session import UpSession
from app.services.account_secrets import decrypt_account_secret, encrypt_plaintext_account_secrets
from app.services.offattack_service import offattack_service
from app.services.settings_service import settings_service
from app.services.telegram_service import send_telegram

logger = logging.getLogger(__name__)

CHARACTER_IN_USE_STATUS = "em uso"
FARM_PREFIX = "farm - "
AGENT_SNAPSHOT_STALE_SECONDS = 90
# Após detectar uma morte, por quanto tempo a queda (online 1->0) ainda é tratada
# como consequência dela (suprime o "caiu sem ser morte"). A queda costuma chegar
# 2+ leituras depois da morte, às vezes com leituras online no meio.
PENDING_DEATH_GRACE_SECONDS = 600
# Janela simétrica: ao ver a queda (online 1->0) SEM morte, espera este tempo por
# um lastDeath mais novo antes de classificar (a fonte atualiza o lastDeath com
# atraso em relação ao online). Enquanto pendente, nada é notificado e o agente
# não reloga (row["offline_death_pending"]).
OFFLINE_DEATH_CONFIRM_SECONDS = int(os.environ.get("OFFLINE_DEATH_CONFIRM_SECONDS", "120"))
# Se o agente reportou início de relog (Account.relog_started_at) há menos que isto,
# a queda é consequência do próprio relog: suprime o aviso "caiu (sem ser morte)".
RELOG_NOTIFY_SUPPRESS_SECONDS = int(os.environ.get("RELOG_NOTIFY_SUPPRESS_SECONDS", "600"))

MAP_NAMES = {
    "0": "Lorencia",
    "1": "Dungeon",
    "2": "Devias",
    "3": "Noria",
    "4": "Lost Tower",
    "6": "Survive",
    "7": "Atlans",
    "8": "Tarkan",
    "9": "Devil Square",
    "10": "Icarus",
    "11": "Blood Castle",
    "12": "Blood Castle",
    "13": "Blood Castle",
    "14": "Blood Castle",
    "15": "Blood Castle",
    "16": "Blood Castle",
    "17": "Blood Castle",
    "18": "Chaos Castle",
    "19": "Chaos Castle",
    "20": "Chaos Castle",
    "21": "Chaos Castle",
    "22": "Chaos Castle",
    "23": "Chaos Castle",
    "24": "Kalima 1",
    "25": "Kalima 2",
    "26": "Kalima 3",
    "27": "Kalima 4",
    "28": "Kalima 5",
    "29": "Kalima 6",
    "30": "Castle Siege",
    "31": "Land of Trials",
    "32": "Devil Square",
    "33": "Aida",
    "34": "Crywolf",
    "36": "Kalima 7",
    "37": "Kanturu 1",
    "38": "Kanturu 2",
    "39": "Kanturu 3",
    "40": "Coliseum",
    "41": "Battle",
    "42": "Refuge",
    "45": "Illusion T.",
    "46": "Illusion T.",
    "47": "Illusion T.",
    "48": "Illusion T.",
    "49": "Illusion T.",
    "50": "Illusion T.",
    "51": "Elbeland",
    "52": "Blood Cast.",
    "53": "Chaos Cast.",
    "56": "Swamp of Ca.",
    "57": "Raklion",
    "58": "Raklion",
    "62": "Santa Town",
    "63": "Vulcanus",
    "64": "Duel Arena",
    "65": "Coliseum",
    "66": "Ice Temple",
    "67": "Double Goer",
    "68": "Double Goer",
    "69": "Imperial G.",
    "70": "Imperial G.",
    "71": "Imperial G.",
    "72": "Imperial G.",
    "79": "L. Market",
    "80": "Karutan 1",
    "81": "Karutan 2",
    "82": "Double Goer",
    "83": "Double Goer",
    "84": "Double Goer",
    "85": "Double Goer",
    "86": "Double Goer",
    "87": "Double Goer",
    "88": "Double Goer",
    "89": "Double Goer",
    "90": "Double Goer",
    "91": "Acheron",
    "92": "Acheron",
    "95": "Deventer",
    "96": "Deventer",
    "97": "Chaos Castle",
    "98": "Illusion T.",
    "99": "Illusion T.",
    "100": "Urk Mountain",
    "101": "Urk Mountain",
    "102": "Devil Square",
    "110": "Nars",
    "112": "Ferea",
    "113": "Nixies Lake",
    "114": "Instance Zone",
    "115": "Labyrinth",
    "116": "Deep Dungeon 1",
    "117": "Deep Dungeon 2",
    "118": "Deep Dungeon 3",
    "119": "Deep Dungeon 4",
    "120": "Deep Dungeon 5",
    "121": "Trial Area",
    "122": "Swamp of Dar.",
    "123": "Kubera Mine 1 (Fire)",
    "124": "Kubera Mine 2",
    "125": "Kubera Mine 3 (Earth)",
    "126": "Kubera Mine 4 (Wind)",
    "127": "Kubera Mine 5 (Dark)",
    "128": "Atlans Abyss 1",
    "129": "Atlans Abyss 2",
    "130": "Atlans Abyss 3",
    "131": "Scorched Can.",
}


TELEGRAM_SETTINGS_TTL = 60.0


class DashboardService:
    def __init__(self) -> None:
        self._cache_guard = threading.Lock()
        self._live_cache: dict[int, tuple[float, dict]] = {}
        self._live_locks: dict[int, threading.Lock] = {}
        self._telegram_cache: dict[int, tuple[float, dict | None]] = {}
        # character_id -> monotonic() de quando a morte foi detectada. Em memória:
        # serve só para a janela de graça do pending_death_offline (o flag em si é
        # persistido na coluna do Character e sobrevive a restart).
        self._death_pending_at: dict[int, float] = {}

    def get_summary(self, db: Session, user_id: int):
        totals = {
            "accounts": db.query(func.count(Account.id)).filter(Account.user_id == user_id).scalar() or 0,
            "characters": db.query(func.count(Character.id)).filter(Character.user_id == user_id).scalar() or 0,
            "categories": db.query(func.count(Category.id)).filter(Category.user_id == user_id).scalar() or 0,
            "category_configs": db.query(func.count(CharacterCategoryConfig.id))
                .join(Character, CharacterCategoryConfig.character_id == Character.id)
                .filter(Character.user_id == user_id)
                .scalar() or 0,
            "farm_sessions": db.query(func.count(FarmSession.id))
                .join(Character, FarmSession.character_id == Character.id)
                .filter(Character.user_id == user_id)
                .scalar() or 0,
            "up_sessions": db.query(func.count(UpSession.id))
                .join(Character, UpSession.character_id == Character.id)
                .filter(Character.user_id == user_id)
                .scalar() or 0,
            "hunt_sessions": db.query(func.count(HuntSession.id))
                .join(Character, HuntSession.character_id == Character.id)
                .filter(Character.user_id == user_id)
                .scalar() or 0,
            "storage_profiles": db.query(func.count(StorageProfile.id))
                .join(Character, StorageProfile.character_id == Character.id)
                .filter(Character.user_id == user_id)
                .scalar() or 0,
            "alerts": db.query(func.count(Alert.id))
                .join(Character, Alert.character_id == Character.id)
                .filter(Character.user_id == user_id)
                .scalar() or 0,
        }

        category_distribution = [
            {
                "category_id": item.category_id,
                "nome": item.nome,
                "cor": item.cor,
                "total_vinculos": item.total_vinculos,
            }
            for item in db.query(
                Category.id.label("category_id"),
                Category.nome.label("nome"),
                Category.cor.label("cor"),
                func.count(CharacterCategoryConfig.id).label("total_vinculos"),
            )
            .filter(Category.user_id == user_id)
            .outerjoin(CharacterCategoryConfig, CharacterCategoryConfig.category_id == Category.id)
            .group_by(Category.id, Category.nome, Category.cor)
            .order_by(Category.nome.asc())
            .all()
        ]

        return {"totals": totals, "category_distribution": category_distribution}

    def get_live(self, db: Session, user_id: int):
        cached = self._get_cached_live(user_id, MEGAMU_LIVE_CACHE_SECONDS, "cache")
        if cached is not None:
            return cached

        lock = self._get_live_lock(user_id)
        with lock:
            cached = self._get_cached_live(user_id, MEGAMU_LIVE_CACHE_SECONDS, "cache")
            if cached is not None:
                return cached

            try:
                snapshot = self._build_live(db, user_id)
            except Exception as exc:
                fallback = self._get_cached_live(
                    user_id,
                    MEGAMU_LIVE_STALE_SECONDS,
                    "stale",
                    error="Falha ao atualizar; exibindo ultimo snapshot recente.",
                )
                if fallback is not None:
                    logger.warning("Usando cache stale do dashboard para user_id=%s: %s", user_id, exc)
                    return fallback
                raise

            self._set_cached_live(user_id, snapshot)
            return snapshot

    def _build_live(self, db: Session, user_id: int):
        synced_at = datetime.now(timezone.utc).isoformat()
        rows = self._get_registered_rows(db, user_id)
        relog_account_ids: set[int] = set()

        if not rows:
            return self._with_live_metadata(
                db,
                user_id,
                {"synced_at": synced_at, "rows": []},
                dashboard_status="updated",
                cache_status="miss",
                cache_age_seconds=0,
            )

        agent_snapshots = self._get_agent_snapshots(db, user_id)
        snapshot_times = [snapshot.synced_at for snapshot in agent_snapshots.values() if snapshot.synced_at]
        if snapshot_times:
            synced_at = max(snapshot_times).isoformat()

        launcher_accounts = self._read_launcher_accounts() if SERVER_DASHBOARD_FETCH_ENABLED else {}
        pending_accounts: list[dict[str, str]] = []

        for row in rows:
            normalized_login = self._normalize_login(row["login"])
            launcher_account = launcher_accounts.get(normalized_login)

            if SERVER_DASHBOARD_FETCH_ENABLED and not launcher_account and row.get("account_key"):
                launcher_account = {
                    "login": row["login"],
                    "key": row["account_key"],
                    "key_m": row.get("account_keym") or "",
                }

            row["telemetry_status"] = "nao_sincronizado"
            row["online"] = None
            row["server"] = None
            row["map_name"] = None
            row["coordinate"] = None
            row["guild"] = None
            row["friends"] = None
            row["locked"] = None
            row["mail_subject"] = None
            row["mail_date"] = None
            row["last_attack_at"] = None
            row["last_attack_by"] = None
            row["last_death_at"] = None
            row["last_death_by"] = None
            row["offline_death"] = False
            row["offline_death_pending"] = False
            row["offline_death_at"] = None
            row["statistic_date"] = None
            row["statistic_last_level"] = None
            row["statistic_last_reset"] = None
            row["statistic_mode"] = None
            row["statistic_offline_count"] = None
            row["source"] = (
                "Login sem chave local no launcher do MEGAMU"
                if SERVER_DASHBOARD_FETCH_ENABLED
                else "Aguardando sync do agente local"
            )

            agent_snapshot = agent_snapshots.get(row["account_id"])
            if agent_snapshot:
                row["_agent_snapshot"] = agent_snapshot
                # Personagem na janela de confirmação de queda: o snapshot do agente
                # pode nunca trazer o lastDeath novo após a desconexão (jogo local na
                # tela de login). Busca também o dashboard externo para mesclar o
                # lastDeath mais novo antes de classificar queda x morte.
                character_ref = row.get("_character_ref")
                if (
                    character_ref is not None
                    and character_ref.offline_check_since is not None
                    and launcher_account
                ):
                    row["_normalized_login"] = normalized_login
                    pending_accounts.append(launcher_account)
                continue

            if not launcher_account:
                continue

            row["_normalized_login"] = normalized_login
            pending_accounts.append(launcher_account)

        if pending_accounts:
            # Release the DB connection while waiting for the external MEGAMU API.
            db.commit()

        dashboard_chars, fetch_error = self._fetch_dashboard_chars(pending_accounts)
        if fetch_error and pending_accounts:
            fallback = self._get_cached_live(
                user_id,
                MEGAMU_LIVE_STALE_SECONDS,
                "stale",
                error=fetch_error,
            )
            if fallback is not None:
                return fallback

        notifications: list[tuple[str, str, str]] = []

        for row in rows:
            agent_snapshot = row.pop("_agent_snapshot", None)
            if agent_snapshot:
                # lastDeath externo buscado durante a janela de confirmação (se houve).
                ext_login = row.pop("_normalized_login", None)
                external_death_at = external_death_by = None
                if ext_login and not fetch_error:
                    ext_data = dashboard_chars.get(ext_login)
                    if isinstance(ext_data, dict) and ext_data:
                        external_death_at = self._normalize_text(ext_data.get("lastDeath"))
                        external_death_by = self._normalize_text(ext_data.get("lastDeathName"))
                relog, notif_type, detail = self._apply_agent_snapshot_to_row(
                    db, row, agent_snapshot, external_death_at, external_death_by
                )
                if relog:
                    relog_account_ids.add(row["account_id"])
                if notif_type:
                    notifications.append((row["nome"], notif_type, detail or ""))
                continue

            normalized_login = row.pop("_normalized_login", None)
            if not normalized_login:
                continue

            if fetch_error:
                row["source"] = fetch_error
                continue

            char_data = dashboard_chars.get(normalized_login)
            if not isinstance(char_data, dict) or not char_data:
                # A API externa NÃO retornou esta conta. Antes ficava online=None para
                # sempre -> o agente trata None como "desconhecido" e NUNCA reloga, então
                # contas "em uso" que caíram ficavam presas offline (causa de "muitas
                # contas não relogadas"). Se o personagem JÁ foi visto online (tem
                # baseline), inferimos offline=False e rodamos o rastreamento normal: a
                # janela de confirmação (offline_check_since, OFFLINE_DEATH_CONFIRM_SECONDS)
                # debouncia hiccups da API antes de o agente relogar; contas nunca-vistas
                # seguem com online=None.
                row["source"] = "Conta nao retornada pelo dashboard do MEGAMU"
                character = row.get("_character_ref")
                if character is not None and self._has_online_history(db, character.id):
                    row["telemetry_status"] = "offline"
                    row["online"] = False
                    row["source"] = "Sem retorno do dashboard (inferido offline)"
                    # Sem dados do dashboard, o relog do agente pularia por "servidor
                    # desconhecido". Herda o último servidor conhecido da conta (mesmo
                    # fallback do /agent/offattack/expired). Crítico p/ contas mortas há
                    # muito tempo, que já saíram do dashboard externo.
                    account_ref = row.get("_account_ref")
                    if not row.get("server") and account_ref is not None and account_ref.last_known_server:
                        row["server"] = self._format_server(account_ref.last_known_server) or str(account_ref.last_known_server)
                    relog, notif_type, detail, offline_death, offline_death_pending, offline_death_at = self._track_status_transition(
                        db, character, False, None,
                        row.get("last_death_at"), row.get("last_death_by"),
                    )
                    row["offline_death"] = offline_death
                    row["offline_death_pending"] = offline_death_pending
                    row["offline_death_at"] = offline_death_at
                    if relog:
                        relog_account_ids.add(row["account_id"])
                    # Suprime o aviso "caiu (sem ser morte)" no caminho de INFERÊNCIA: aqui
                    # não vemos a conta (info menos confiável) e, no 1º build pós-deploy,
                    # contas presas há tempo resolveriam a janela de uma vez, gerando um
                    # surto de notificações. O relog ainda ocorre (guiado por online=False).
                    # Quedas em tempo real seguem avisando pelo caminho normal do dashboard.
                    if notif_type and notif_type != "went_offline":
                        notifications.append((row["nome"], notif_type, detail or ""))
                continue

            is_online = self._parse_online(char_data.get("online"))
            megamu_reset = self._parse_int(char_data.get("reset"))
            character = row.pop("_character_ref")

            if megamu_reset is not None:
                row["resets"] = megamu_reset
                if character.resets != megamu_reset:
                    character.resets = megamu_reset

            row["telemetry_status"] = "online" if is_online else "offline"
            row["online"] = is_online
            row["server"] = self._format_server(char_data.get("server"))
            row["map_name"] = self._map_name(char_data.get("map"))
            row["coordinate"] = self._format_coordinate(char_data.get("x"), char_data.get("y"))
            row["guild"] = self._normalize_text(char_data.get("guild"))
            row["friends"] = self._normalize_text(char_data.get("friends"))
            row["locked"] = self._parse_flag(char_data.get("locked"))
            row["mail_subject"] = self._normalize_text(char_data.get("mailSubject"))
            row["mail_date"] = self._normalize_text(char_data.get("mailDate"))
            row["last_attack_at"] = self._normalize_text(char_data.get("lastAttack"))
            row["last_attack_by"] = self._normalize_text(char_data.get("lastAttackName"))
            row["last_death_at"] = self._normalize_text(char_data.get("lastDeath"))
            row["last_death_by"] = self._normalize_text(char_data.get("lastDeathName"))
            row["statistic_date"] = self._normalize_text(char_data.get("statisticDate"))
            row["statistic_last_level"] = self._parse_int(char_data.get("statisticLastLevel"))
            row["statistic_last_reset"] = self._parse_int(char_data.get("statisticLastReset"))
            row["statistic_mode"] = self._normalize_text(char_data.get("statisticMode"))
            current_offline_count = self._parse_int(char_data.get("statisticOfflineCount"))
            row["statistic_offline_count"] = current_offline_count
            row["source"] = "dashboard.megamu.net"

            # Rastrear transições e detectar MORTE real (vs queda) via last_death_at.
            relog, notif_type, detail, offline_death, offline_death_pending, offline_death_at = self._track_status_transition(
                db, character, is_online, current_offline_count,
                row.get("last_death_at"), row.get("last_death_by"),
            )
            row["offline_death"] = offline_death
            row["offline_death_pending"] = offline_death_pending
            row["offline_death_at"] = offline_death_at
            if relog:
                relog_account_ids.add(row["account_id"])
            if notif_type:
                notifications.append((row["nome"], notif_type, detail or ""))

        # Classifica o motivo do offline: VIP expirado (bloqueia relog). A morte ja
        # foi classificada acima por _track_status_transition (sinal last_death_at).
        for row in rows:
            notifications.extend(self._classify_offline_reason(row))

        # Commit sempre: transições + atualizações de resets + bloqueios de VIP
        db.commit()

        if notifications:
            self._dispatch_telegram_notifications(db, user_id, notifications)

        for row in rows:
            row.pop("_character_ref", None)
            row.pop("_account_ref", None)
            row.pop("account_key", None)
            row.pop("account_keym", None)

        default_duration = self._offattack_default_duration(db, user_id)
        offattack_service.check_status(
            db, rows, default_duration=default_duration,
            user_id=user_id, relog_account_ids=relog_account_ids,
        )

        rows.sort(key=self._row_sort_key)

        return self._with_live_metadata(
            db,
            user_id,
            {"synced_at": synced_at, "rows": rows},
            dashboard_status="updated" if not fetch_error else "degraded",
            cache_status="miss",
            cache_age_seconds=0,
            megamu_error=fetch_error,
        )

    def _get_live_lock(self, user_id: int) -> threading.Lock:
        with self._cache_guard:
            lock = self._live_locks.get(user_id)
            if lock is None:
                lock = threading.Lock()
                self._live_locks[user_id] = lock
            return lock

    def _get_cached_live(
        self,
        user_id: int,
        max_age_seconds: int,
        cache_status: str,
        error: str | None = None,
    ) -> dict | None:
        with self._cache_guard:
            entry = self._live_cache.get(user_id)
            if entry is None:
                return None
            cached_at, snapshot = entry
            age_seconds = monotonic() - cached_at
            if age_seconds > max_age_seconds:
                return None
            cached = copy.deepcopy(snapshot)

        cached["cache_status"] = cache_status
        cached["cache_age_seconds"] = round(age_seconds, 1)
        cached["dashboard_status"] = "cached" if cache_status == "cache" else "stale"
        self._adjust_cached_countdowns(cached, age_seconds)
        if error:
            cached["megamu_error"] = error
        self._refresh_cached_metadata(cached)
        return cached

    def _set_cached_live(self, user_id: int, snapshot: dict) -> None:
        with self._cache_guard:
            self._live_cache[user_id] = (monotonic(), copy.deepcopy(snapshot))

    def invalidate_live_cache(self, user_id: int) -> None:
        with self._cache_guard:
            self._live_cache.pop(user_id, None)

    def _row_sort_key(self, row: dict) -> tuple:
        status = (row.get("status_geral") or "").strip().lower()
        map_name = (row.get("map_name") or "").strip().lower()
        server_raw = (row.get("server") or row.get("last_server") or "")
        try:
            sv = int(str(server_raw).upper().replace("SV", "").strip())
        except (ValueError, TypeError):
            sv = 9999
        return (status, map_name, sv)

    def _with_live_metadata(
        self,
        db: Session,
        user_id: int,
        snapshot: dict,
        *,
        dashboard_status: str,
        cache_status: str,
        cache_age_seconds: float,
        megamu_error: str | None = None,
    ) -> dict:
        now = datetime.now(timezone.utc)
        status = (
            db.query(AgentStatus)
            .filter(AgentStatus.user_id == user_id)
            .first()
        )

        last_seen_at = self._ensure_aware(status.last_seen_at) if status and status.last_seen_at else None
        last_config_synced_at = (
            self._ensure_aware(status.last_config_synced_at)
            if status and status.last_config_synced_at
            else None
        )
        last_seen_age = self._age_seconds(last_seen_at, now)
        config_age = self._age_seconds(last_config_synced_at, now)
        dashboard_age = self._age_seconds(self._parse_iso_datetime(snapshot.get("synced_at")), now)
        agent_online = last_seen_age is not None and last_seen_age <= AGENT_ONLINE_SECONDS

        snapshot.update({
            "dashboard_status": dashboard_status,
            "dashboard_age_seconds": dashboard_age,
            "cache_status": cache_status,
            "cache_age_seconds": cache_age_seconds,
            "megamu_error": megamu_error,
            "agent_status": "online" if agent_online else ("offline" if last_seen_at else "never_seen"),
            "agent_online": agent_online,
            "agent_last_seen_at": last_seen_at.isoformat() if last_seen_at else None,
            "agent_last_seen_age_seconds": last_seen_age,
            "agent_config_synced_at": last_config_synced_at.isoformat() if last_config_synced_at else None,
            "agent_config_age_seconds": config_age,
            "agent_config_account_count": status.config_account_count if status else None,
        })
        return snapshot

    def _parse_iso_datetime(self, value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            return self._ensure_aware(datetime.fromisoformat(value))
        except (TypeError, ValueError):
            return None

    def _ensure_aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    def _age_seconds(self, value: datetime | None, now: datetime) -> float | None:
        if value is None:
            return None
        return max(0.0, round((now - value).total_seconds(), 1))

    def _refresh_cached_metadata(self, snapshot: dict) -> None:
        now = datetime.now(timezone.utc)
        dashboard_at = self._parse_iso_datetime(snapshot.get("synced_at"))
        agent_seen_at = self._parse_iso_datetime(snapshot.get("agent_last_seen_at"))
        config_synced_at = self._parse_iso_datetime(snapshot.get("agent_config_synced_at"))
        agent_seen_age = self._age_seconds(agent_seen_at, now)
        agent_online = agent_seen_age is not None and agent_seen_age <= AGENT_ONLINE_SECONDS

        snapshot["dashboard_age_seconds"] = self._age_seconds(dashboard_at, now)
        snapshot["agent_last_seen_age_seconds"] = agent_seen_age
        snapshot["agent_online"] = agent_online
        snapshot["agent_status"] = "online" if agent_online else ("offline" if agent_seen_at else "never_seen")
        snapshot["agent_config_age_seconds"] = self._age_seconds(config_synced_at, now)

    def _adjust_cached_countdowns(self, snapshot: dict, age_seconds: float) -> None:
        for row in snapshot.get("rows", []):
            remaining = row.get("offattack_remaining")
            if remaining is None:
                continue
            try:
                row["offattack_remaining"] = max(0, float(remaining) - age_seconds)
            except (TypeError, ValueError):
                row["offattack_remaining"] = remaining

    def _get_agent_snapshots(self, db: Session, user_id: int) -> dict[int, AgentLiveSnapshot]:
        snapshots = (
            db.query(AgentLiveSnapshot)
            .filter(AgentLiveSnapshot.user_id == user_id)
            .all()
        )
        return {snapshot.account_id: snapshot for snapshot in snapshots}

    def _snapshot_age_seconds(self, snapshot: AgentLiveSnapshot) -> float | None:
        synced_at = snapshot.synced_at
        if synced_at is None:
            return None
        if synced_at.tzinfo is None:
            synced_at = synced_at.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - synced_at).total_seconds()

    def _is_agent_snapshot_fresh(self, snapshot: AgentLiveSnapshot) -> bool:
        age = self._snapshot_age_seconds(snapshot)
        return age is not None and age <= AGENT_SNAPSHOT_STALE_SECONDS

    def _apply_agent_snapshot_to_row(
        self,
        db: Session,
        row: dict,
        snapshot: AgentLiveSnapshot,
        external_death_at: str | None = None,
        external_death_by: str | None = None,
    ) -> tuple[bool, str | None, str | None]:
        character = row.get("_character_ref")

        # Mescla o lastDeath do dashboard externo (buscado durante a janela de
        # confirmação de queda) com o do snapshot, ficando com o MAIS NOVO — o
        # snapshot do agente pode parar no valor antigo após a desconexão.
        death_at = snapshot.last_death_at
        death_by = snapshot.last_death_by
        if external_death_at:
            snap_dt = self._parse_dt(death_at)
            ext_dt = self._parse_dt(external_death_at)
            if death_at is None or (snap_dt is not None and ext_dt is not None and ext_dt > snap_dt):
                death_at = external_death_at
                death_by = external_death_by

        if snapshot.resets is not None:
            row["resets"] = snapshot.resets
            if character and character.resets != snapshot.resets:
                character.resets = snapshot.resets

        if snapshot.level is not None:
            row["level"] = snapshot.level
            if character and character.level != snapshot.level:
                character.level = snapshot.level

        if snapshot.master_level is not None:
            row["master_level"] = snapshot.master_level
            if character and character.master_level != snapshot.master_level:
                character.master_level = snapshot.master_level

        if snapshot.ruud is not None:
            row["ruud"] = snapshot.ruud
            if character and character.ruud != snapshot.ruud:
                character.ruud = snapshot.ruud

        is_fresh = self._is_agent_snapshot_fresh(snapshot)
        if is_fresh and snapshot.online is not None:
            row["telemetry_status"] = "online" if snapshot.online else "offline"
        elif is_fresh:
            row["telemetry_status"] = "sincronizado"
        else:
            row["telemetry_status"] = "desatualizado"

        row["online"] = snapshot.online
        row["server"] = self._format_server(snapshot.server) or snapshot.server
        row["map_name"] = snapshot.map_name or self._map_name(snapshot.map_id)
        row["coordinate"] = snapshot.coordinate or self._format_coordinate(snapshot.x, snapshot.y)
        row["guild"] = snapshot.guild
        row["friends"] = snapshot.friends
        row["locked"] = snapshot.locked
        row["mail_subject"] = snapshot.mail_subject
        row["mail_date"] = snapshot.mail_date
        row["last_attack_at"] = snapshot.last_attack_at
        row["last_attack_by"] = snapshot.last_attack_by
        row["last_death_at"] = death_at
        row["last_death_by"] = death_by
        row["statistic_date"] = snapshot.statistic_date
        row["statistic_last_level"] = snapshot.statistic_last_level
        row["statistic_last_reset"] = snapshot.statistic_last_reset
        row["statistic_mode"] = snapshot.statistic_mode
        row["statistic_offline_count"] = snapshot.statistic_offline_count
        row["source"] = "Agente local" if is_fresh else "Agente local sem sync recente"

        if not is_fresh or character is None or snapshot.online is None:
            return False, None, None

        relog, notif_type, detail, offline_death, offline_death_pending, offline_death_at = self._track_status_transition(
            db,
            character,
            snapshot.online,
            snapshot.statistic_offline_count,
            death_at,
            death_by,
        )
        row["offline_death"] = offline_death
        row["offline_death_pending"] = offline_death_pending
        row["offline_death_at"] = offline_death_at
        return relog, notif_type, detail

    def _get_registered_rows(self, db: Session, user_id: int):
        status_col = func.lower(func.trim(Character.status_geral))
        query = (
            db.query(Character, Account)
            .join(Account, Character.account_id == Account.id)
            .filter(
                Account.user_id == user_id,
                Character.status_geral.isnot(None),
                status_col != "",
            )
            .order_by(Character.nome.asc())
        )

        accounts = query.all()
        changed = False
        for _character, account in accounts:
            changed = encrypt_plaintext_account_secrets(account) or changed
        if changed:
            db.commit()
            for _character, account in accounts:
                db.refresh(account)

        include_account_secrets = SERVER_DASHBOARD_FETCH_ENABLED

        return [
            {
                "character_id": character.id,
                "account_id": account.id,
                "nome": character.nome,
                "login": account.login,
                "classe": character.classe,
                "resets": character.resets,
                "level": character.level,
                "master_level": character.master_level,
                "ruud": character.ruud,
                "status_geral": character.status_geral,
                "santa_group": character.santa_group,
                "account_observacoes": account.observacoes,
                "account_key": decrypt_account_secret(account, "key") if include_account_secrets else None,
                "account_keym": decrypt_account_secret(account, "keym") if include_account_secrets else None,
                "character_observacoes": character.observacoes,
                "vip_expira_em": account.vip_expira_em,
                "relog_blocked": bool(account.relog_blocked),
                "block_reason": account.relog_blocked_reason,
                "_character_ref": character,
                "_account_ref": account,
            }
            for character, account in accounts
        ]

    def _read_launcher_accounts(self):
        if not MEGAMU_CONFIG_FILE.exists():
            return {}

        try:
            payload = json.loads(MEGAMU_CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

        accounts = payload.get("accounts") or {}
        accounts_m = payload.get("accountsM") or {}
        normalized_accounts_m = {
            self._normalize_login(str(login)): str(value)
            for login, value in accounts_m.items()
            if self._normalize_login(str(login))
        }

        launcher_accounts = {}
        for login, key in accounts.items():
            normalized_login = self._normalize_login(str(login))
            if not normalized_login:
                continue

            launcher_accounts[normalized_login] = {
                "login": str(login),
                "key": str(key),
                "key_m": normalized_accounts_m.get(normalized_login, ""),
            }

        return launcher_accounts

    def _fetch_dashboard_chars(self, accounts: list[dict[str, str]]):
        if not accounts:
            return {}, None

        payload = {
            "accounts[]": [item["login"] for item in accounts],
            "keys[]": [item["key"] for item in accounts],
            "keysM[]": [item["key_m"] for item in accounts],
            "version": MEGAMU_DASHBOARD_VERSION,
        }
        body = urlencode(payload, doseq=True).encode("utf-8")
        request = Request(
            MEGAMU_DASHBOARD_URL,
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "Mozilla/5.0",
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=MEGAMU_DASHBOARD_TIMEOUT_SECONDS) as response:
                parsed = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, OSError, json.JSONDecodeError) as exc:
            logger.warning("Falha ao consultar dashboard MEGAMU no live: %s", exc)
            return {}, "Falha ao consultar o dashboard do MEGAMU"

        chars = parsed.get("chars") or {}
        normalized_chars = {}
        for login, char_data in chars.items():
            normalized_login = self._normalize_login(str(login))
            if not normalized_login:
                continue
            normalized_chars[normalized_login] = char_data

        return normalized_chars, None

    def _normalize_login(self, value: str | None):
        return value.strip().lower() if value else ""

    def _parse_online(self, value):
        return str(value).strip() in {"1", "true", "True"}

    def _parse_flag(self, value):
        if value is None:
            return None

        return str(value).strip() in {"1", "true", "True"}

    def _parse_int(self, value):
        if value is None:
            return None

        try:
            return int(str(value).strip())
        except (TypeError, ValueError):
            return None

    def _normalize_text(self, value):
        if value is None:
            return None

        normalized = str(value).strip()
        return normalized or None

    def _format_server(self, value):
        server_number = self._parse_int(value)
        if server_number is None:
            return None

        return f"Sv{server_number}"

    def _map_name(self, map_value):
        if map_value is None:
            return None

        map_id = str(map_value).strip()
        if not map_id:
            return None

        return MAP_NAMES.get(map_id, f"Mapa {map_id}")

    def _format_coordinate(self, x_value, y_value):
        x_text = str(x_value).strip() if x_value is not None else ""
        y_text = str(y_value).strip() if y_value is not None else ""

        if not x_text or not y_text:
            return None

        return f"{x_text}, {y_text}"

    def _track_status_transition(
        self,
        db: Session,
        character: Character,
        is_online: bool,
        current_offline_count: int | None,
        last_death_at: str | None = None,
        last_death_by: str | None = None,
    ) -> tuple[bool, str | None, str | None, bool, bool, str | None]:
        """Rastreia transições de status e detecta MORTE real (vs queda comum).

        Morte é detectada comparando `last_death_at` com o último valor conhecido por
        personagem (`Character.last_known_death_at`) — imune a fuso horário, igual à
        lógica do agente. Houve morte quando o timestamp fica MAIS NOVO entre leituras;
        mudança para um valor mais antigo (troca de servidor/fonte) não é morte.

        Retorna (relog_detected, notification_type, detail, offline_death,
        offline_death_pending):
        - notification_type "death" (detail = quem matou) tem precedência;
        - "went_offline" quando cai (online 1→0) sem ser morte — emitido só DEPOIS
          da janela de confirmação (ver abaixo);
        - offline_death: o personagem está offline E a causa foi morte (persistido nas
          transições — sobrevive a restart do agente, que usa isso para NÃO relogar);
        - offline_death_pending: a queda foi vista mas a classificação queda x morte
          ainda está na janela de confirmação (`Character.offline_check_since`,
          OFFLINE_DEATH_CONFIRM_SECONDS). O lastDeath da fonte atualiza com atraso em
          relação ao online; sem essa janela, morte vira "caiu sem ser morte" e o
          agente reloga um personagem morto. Enquanto pendente nada é notificado
          (nunca notificar duas vezes) e o agente não reloga.
        relog_detected é sempre False aqui (morte não reloga; o relog do gatilho 2 é
        decidido pelo agente a partir de /dashboard/live).
        """
        notification_type: str | None = None
        detail: str | None = None
        offline_death = False
        offline_death_pending = False
        offline_death_at: str | None = None
        try:
            # ── detecção de morte por mudança de last_death_at ──────────────────────
            # Morte = lastDeath ficou MAIS NOVO que o baseline. Mudança para um valor
            # mais antigo não é morte: acontece ao trocar de servidor (estatística por
            # servidor) ou de fonte (agente local vs dashboard externo, formatos
            # diferentes do mesmo evento). Comparamos os dois timestamps entre si
            # (mesma origem de relógio), nunca com a hora de parede — imune a fuso.
            stored_death = character.last_known_death_at
            had_death_baseline = stored_death is not None
            current_death = (last_death_at or "").strip() or None
            death_changed = False
            if current_death is not None and current_death != stored_death:
                if not had_death_baseline:
                    # Primeira observação = baseline silencioso (evita "morte" falsa no deploy).
                    character.last_known_death_at = current_death
                else:
                    current_dt = self._parse_dt(current_death)
                    stored_dt = self._parse_dt(stored_death)
                    if current_dt is not None and stored_dt is not None:
                        if current_dt > stored_dt:
                            death_changed = True
                            character.last_known_death_at = current_death
                        # mais antigo/igual: morte velha de outro servidor/fonte —
                        # mantém o baseline mais novo para não oscilar A->B->A.
                    else:
                        # Formato não parseável: comportamento antigo (mudou => morte).
                        death_changed = True
                        character.last_known_death_at = current_death
            if had_death_baseline and death_changed:
                notification_type = "death"
                detail = (last_death_by or "").strip() or None
                # A queda (online 1->0) causada por esta morte costuma chegar só
                # leituras DEPOIS. Marca para não classificá-la como "caiu sem morte".
                character.pending_death_offline = True
                self._death_pending_at[character.id] = monotonic()

            last_transition = (
                db.query(CharacterStatusTransition)
                .filter(CharacterStatusTransition.character_id == character.id)
                .order_by(CharacterStatusTransition.created_at.desc())
                .first()
            )

            is_online_int = 1 if is_online else 0

            # Sem registro prévio → criar baseline para comparações futuras
            if last_transition is None:
                db.add(CharacterStatusTransition(
                    character_id=character.id,
                    previous_status=character.status_geral,
                    new_status=character.status_geral,
                    was_online=None,
                    is_online=is_online_int,
                    offline_count_before=None,
                    offline_count_after=current_offline_count,
                    reason="baseline",
                ))
                offline_death = not is_online and notification_type == "death"
                if offline_death:
                    offline_death_at = self._offline_death_at(db, character.id)
                return False, notification_type, detail, offline_death, offline_death_pending, offline_death_at

            previous_online = last_transition.is_online
            previous_offline_count = last_transition.offline_count_after

            should_track = False
            reason = None

            # Mudança normal online ↔ offline. Só vira "went_offline" se NÃO foi morte
            # (a morte tem precedência e já foi sinalizada acima).
            if previous_online != is_online_int:
                should_track = True
                reason = "online_status_change"
                if not is_online and previous_online == 1:
                    # Caiu (online 1->0). É morte se foi vista nesta leitura OU se ficou
                    # pendente de uma morte detectada na leitura anterior (a queda é a
                    # consequência dela).
                    if notification_type == "death":
                        reason = "death"
                        character.offline_check_since = None
                    elif character.pending_death_offline:
                        reason = "death_offline"  # consequência da morte; não avisa "caiu"
                        character.offline_check_since = None
                    else:
                        # Sem morte vista AINDA — mas o lastDeath da fonte atualiza com
                        # atraso em relação ao online. Abre a janela de confirmação em
                        # vez de notificar "caiu" já; a classificação (morte x queda)
                        # sai nas próximas leituras.
                        character.offline_check_since = datetime.now(timezone.utc)
                        offline_death_pending = True

            # ── resolve a janela de confirmação aberta numa leitura anterior ────────
            if character.offline_check_since is not None and not offline_death_pending:
                if death_changed:
                    # lastDeath mais novo chegou enquanto offline: a queda foi MORTE.
                    # A notificação "death" (única) já foi montada acima; o histórico
                    # ganha reason "death" pelo bloco death_changed abaixo.
                    character.offline_check_since = None
                elif is_online:
                    # Voltou online dentro da janela: queda momentânea — sem aviso.
                    character.offline_check_since = None
                else:
                    elapsed = self._offline_check_elapsed(character.offline_check_since)
                    if elapsed is None or elapsed >= OFFLINE_DEATH_CONFIRM_SECONDS:
                        # Janela venceu sem morte: agora sim, queda comum. Mas se o
                        # agente reportou início de relog há pouco, a queda é dele —
                        # não avisa "caiu" (só a notificação; o resto segue igual).
                        character.offline_check_since = None
                        relog_elapsed = self._offline_check_elapsed(
                            getattr(character.account, "relog_started_at", None)
                        )
                        recent_relog = (
                            relog_elapsed is not None
                            and relog_elapsed < RELOG_NOTIFY_SUPPRESS_SECONDS
                        )
                        if notification_type is None and not recent_relog:
                            notification_type = "went_offline"
                    else:
                        offline_death_pending = True

            # Consome/limpa o marcador de morte pendente. Leituras online logo após a
            # morte NÃO limpam: a queda costuma chegar 2+ leituras depois (com leituras
            # online no meio) e limpá-lo cedo gerava o aviso duplo "morreu" + "caiu".
            if not is_online and previous_online == 1:
                character.pending_death_offline = False  # a queda já consumiu o pendente
                self._death_pending_at.pop(character.id, None)
            elif is_online and not death_changed and character.pending_death_offline:
                pending_since = self._death_pending_at.get(character.id)
                if (
                    pending_since is None  # restart do backend: sem cronômetro, limpa
                    or monotonic() - pending_since >= PENDING_DEATH_GRACE_SECONDS
                ):
                    character.pending_death_offline = False  # seguiu vivo online
                    self._death_pending_at.pop(character.id, None)

            # offline_count subiu sem mudança de estado visível (histórico apenas).
            if (
                not should_track
                and current_offline_count is not None
                and previous_offline_count is not None
                and current_offline_count > previous_offline_count
            ):
                should_track = True
                reason = "offline_count_increase"

            if death_changed:
                # Registra a morte no histórico de transições.
                should_track = True
                reason = "death"

            if should_track and reason:
                db.add(CharacterStatusTransition(
                    character_id=character.id,
                    previous_status=last_transition.new_status,
                    new_status=character.status_geral,
                    was_online=previous_online,
                    is_online=is_online_int,
                    offline_count_before=previous_offline_count,
                    offline_count_after=current_offline_count,
                    reason=reason,
                ))

            # ── personagem offline por morte? ────────────────────────────────────────
            # Vai para row["offline_death"] no /dashboard/live: o agente NÃO reloga
            # (promessa do aviso "morreu, não vou relogar"), mesmo após reiniciar.
            if not is_online:
                if notification_type == "death" or (reason or "") in ("death", "death_offline"):
                    offline_death = True
                else:
                    offline_death = self.offline_due_death(db, character.id)
                if offline_death:
                    offline_death_at = self._offline_death_at(db, character.id)

        except Exception:
            logger.exception("Erro no rastreamento de transição para character %s", character.id)

        return False, notification_type, detail, offline_death, offline_death_pending, offline_death_at

    @staticmethod
    def _offline_check_elapsed(since) -> float | None:
        """Segundos desde a abertura da janela de confirmação (tz-robusto)."""
        if since is None:
            return None
        try:
            if since.tzinfo is None:
                since = since.replace(tzinfo=timezone.utc)
            return (datetime.now(timezone.utc) - since).total_seconds()
        except Exception:
            return None

    def _has_online_history(self, db: Session, character_id: int) -> bool:
        """True se o personagem JÁ foi visto online alguma vez (há transição is_online=1).

        Usado para inferir queda quando o dashboard externo deixa de retornar a conta:
        só tratamos "sumiu do dashboard" como offline para quem TEM baseline online —
        nunca asseramos offline de uma conta nunca-vista (evita inventar estado e
        relogar à toa)."""
        return db.query(
            db.query(CharacterStatusTransition.id)
            .filter(
                CharacterStatusTransition.character_id == character_id,
                CharacterStatusTransition.is_online == 1,
            )
            .exists()
        ).scalar() or False

    def offline_due_death(self, db: Session, character_id: int) -> bool:
        """True se o personagem morreu desde a última vez em que foi visto online.

        Consulta as transições persistidas (`reason` em death/death_offline após o
        último registro online). Compartilhado com /agent/offattack/expired para
        manter a promessa "morreu → não vou relogar" em todos os gatilhos.
        """
        last_online_at = (
            db.query(CharacterStatusTransition.created_at)
            .filter(
                CharacterStatusTransition.character_id == character_id,
                CharacterStatusTransition.is_online == 1,
            )
            .order_by(CharacterStatusTransition.created_at.desc())
            .limit(1)
            .scalar()
        )
        death_q = db.query(CharacterStatusTransition.id).filter(
            CharacterStatusTransition.character_id == character_id,
            CharacterStatusTransition.reason.in_(("death", "death_offline")),
        )
        if last_online_at is not None:
            death_q = death_q.filter(CharacterStatusTransition.created_at > last_online_at)
        return db.query(death_q.exists()).scalar() or False

    def offline_death_since(self, db: Session, character_id: int):
        """Instante (UTC, tz-aware) da morte que iniciou o offline atual: a transição
        death/death_offline MAIS ANTIGA após o último registro online. created_at é
        gravado em UTC no momento da detecção (com o poller 24/7, ≈ a morte real) e é
        persistido -> o agente ancora o hold de ~1h nele, preciso e imune a fuso,
        mesmo após reiniciar. None se não houver morte no episódio offline atual."""
        last_online_at = (
            db.query(CharacterStatusTransition.created_at)
            .filter(
                CharacterStatusTransition.character_id == character_id,
                CharacterStatusTransition.is_online == 1,
            )
            .order_by(CharacterStatusTransition.created_at.desc())
            .limit(1)
            .scalar()
        )
        q = db.query(CharacterStatusTransition.created_at).filter(
            CharacterStatusTransition.character_id == character_id,
            CharacterStatusTransition.reason.in_(("death", "death_offline")),
        )
        if last_online_at is not None:
            q = q.filter(CharacterStatusTransition.created_at > last_online_at)
        return q.order_by(CharacterStatusTransition.created_at.asc()).limit(1).scalar()

    def _offline_death_at(self, db: Session, character_id: int) -> str | None:
        """ISO-8601 UTC do instante da morte (offline_death_since), com fallback em
        'agora' caso o offline_death tenha sido detectado sem uma transição death
        registrada (ex.: baseline). Sempre tz-aware para o agente ancorar a 1h."""
        dt = self.offline_death_since(db, character_id) or datetime.now(timezone.utc)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()

    # ── classificacao do motivo do offline (morte / VIP) ────────────────────────
    @staticmethod
    def _parse_dt(value):
        if not value:
            return None
        s = str(value).strip()
        if not s:
            return None
        parsed = None
        try:
            parsed = datetime.fromisoformat(s)
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
                try:
                    parsed = datetime.strptime(s, fmt)
                    break
                except ValueError:
                    continue
        if parsed is not None and parsed.tzinfo is not None:
            parsed = parsed.replace(tzinfo=None)
        return parsed

    @classmethod
    def _vip_is_expired(cls, value) -> bool:
        dt = cls._parse_dt(value)
        if dt is None:
            return False
        return dt < datetime.now()

    def _classify_offline_reason(self, row: dict) -> list[tuple[str, str, str]]:
        """VIP expirado -> bloqueia relog e avisa (uma vez); VIP valido -> desbloqueia.

        Retorna notificacoes (nome, tipo, detalhe) a enviar.
        """
        account = row.get("_account_ref")
        notifs: list[tuple[str, str, str]] = []
        if account is None:
            return notifs
        if self._vip_is_expired(row.get("vip_expira_em")):
            row["relog_blocked"] = True
            row["block_reason"] = "vip_expired"
            already_blocked = account.relog_blocked and account.relog_blocked_reason == "vip_expired"
            if not already_blocked:
                account.relog_blocked = True
                account.relog_blocked_reason = "vip_expired"
                notifs.append((row.get("nome") or row.get("login") or "?", "vip_expired", row.get("login") or ""))
        else:
            if account.relog_blocked and account.relog_blocked_reason == "vip_expired":
                account.relog_blocked = False
                account.relog_blocked_reason = None
            row["relog_blocked"] = bool(account.relog_blocked)
            row["block_reason"] = account.relog_blocked_reason
        return notifs

    def _offattack_default_duration(self, db: Session, user_id: int) -> float:
        """Duracao padrao do offattack do usuario (setting), com fallback 12h."""
        setting = settings_service.get_by_key(db, "offattack_default_duration_hours", user_id)
        if setting and setting.valor:
            try:
                value = float(str(setting.valor).replace(",", "."))
                if 0 < value <= 24:
                    return value
            except (TypeError, ValueError):
                pass
        return 12.0

    def _get_telegram_settings(self, db: Session, user_id: int) -> dict | None:
        with self._cache_guard:
            cached = self._telegram_cache.get(user_id)
            if cached is not None and monotonic() - cached[0] < TELEGRAM_SETTINGS_TTL:
                return cached[1]

        enabled = settings_service.get_by_key(db, "telegram_notify_enabled", user_id)
        if not enabled or enabled.valor != "true":
            with self._cache_guard:
                self._telegram_cache[user_id] = (monotonic(), None)
            return None

        token = settings_service.get_by_key(db, "telegram_bot_token", user_id)
        chat_id = settings_service.get_by_key(db, "telegram_chat_id", user_id)
        if not token or not token.valor or not chat_id or not chat_id.valor:
            with self._cache_guard:
                self._telegram_cache[user_id] = (monotonic(), None)
            return None

        settings = {"token": token.valor, "chat_id": chat_id.valor}
        with self._cache_guard:
            self._telegram_cache[user_id] = (monotonic(), settings)
        return settings

    def _dispatch_telegram_notifications(self, db: Session, user_id: int, notifications: list[tuple[str, str]]) -> None:
        settings = self._get_telegram_settings(db, user_id)
        if not settings:
            return

        token = settings["token"]
        chat_id = settings["chat_id"]

        async def _send_all():
            for char_name, notif_type, detail in notifications:
                if notif_type == "death":
                    by = f" — morto por {detail}" if detail else ""
                    text = f"💀 <b>{char_name}</b> morreu{by} (não vou relogar)"
                elif notif_type == "vip_expired":
                    alvo = detail or char_name
                    text = f"⛔ VIP da conta <b>{alvo}</b> expirou — relog pausado até reconfigurar no site"
                elif notif_type == "went_offline":
                    text = f"⚠️ <b>{char_name}</b> caiu (sem ser morte)"
                else:
                    continue
                await send_telegram(token, chat_id, text)

        threading.Thread(target=lambda: __import__("asyncio").run(_send_all()), daemon=True).start()


dashboard_service = DashboardService()
