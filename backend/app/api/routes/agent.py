import asyncio
import threading
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, get_current_identity
from app.models.account import Account
from app.models.agent_live_snapshot import AgentLiveSnapshot
from app.models.agent_status import AgentStatus
from app.models.character import Character
from app.models.offattack_session import OffAttackSession
from app.services.accounts_service import accounts_service
from app.services.global_settings_service import global_settings_service
from app.services.settings_service import settings_service
from app.services.telegram_service import send_telegram


def _send_user_telegram(db: Session, user_id: int, text: str) -> None:
    """Envia uma mensagem ao Telegram do usuario (se configurado), em background."""
    enabled = settings_service.get_by_key(db, "telegram_notify_enabled", user_id)
    if not enabled or enabled.valor != "true":
        return
    token = settings_service.get_by_key(db, "telegram_bot_token", user_id)
    chat_id = settings_service.get_by_key(db, "telegram_chat_id", user_id)
    if not token or not token.valor or not chat_id or not chat_id.valor:
        return
    threading.Thread(
        target=lambda: asyncio.run(send_telegram(token.valor, chat_id.valor, text)),
        daemon=True,
    ).start()

router = APIRouter(prefix="/agent", tags=["agent"])


# ── /agent/sync ───────────────────────────────────────────────────────────────

class AgentSyncPayload(BaseModel):
    chars: dict[str, dict]  # {"login": {"reset": 150, ...}}


class AgentConfigPayload(BaseModel):
    accounts: dict[str, dict]  # {"login": {"key": "...", "key_m": "..."}}


class AgentPingPayload(BaseModel):
    version: str | None = None


def _touch_agent_status(
    db: Session,
    user_id: int,
    now: datetime | None = None,
    *,
    config_synced: bool = False,
    config_account_count: int | None = None,
    agent_version: str | None = None,
) -> AgentStatus:
    now = now or datetime.now(timezone.utc)
    status = (
        db.query(AgentStatus)
        .filter(AgentStatus.user_id == user_id)
        .first()
    )
    if status is None:
        status = AgentStatus(user_id=user_id)
        db.add(status)

    status.last_seen_at = now
    if config_synced:
        status.last_config_synced_at = now
        status.config_account_count = config_account_count
    if agent_version:
        status.agent_version = agent_version[:50]

    return status


def _normalize_text(value, max_len: int = 255) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    if not normalized:
        return None
    return normalized[:max_len]


def _parse_int(value) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _parse_bool(value) -> bool | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "sim"}:
        return True
    if text in {"0", "false", "no", "nao", "não"}:
        return False
    return None


def _first_int(data: dict, *keys: str) -> int | None:
    for key in keys:
        parsed = _parse_int(data.get(key))
        if parsed is not None:
            return parsed
    return None


def _format_coordinate(x_value, y_value) -> str | None:
    x_text = str(x_value).strip() if x_value is not None else ""
    y_text = str(y_value).strip() if y_value is not None else ""
    if not x_text or not y_text:
        return None
    return f"{x_text}, {y_text}"


@router.post("/config")
def agent_config_sync(
    payload: AgentConfigPayload,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    created = []
    updated = []
    skipped = []

    for login, data in payload.accounts.items():
        normalized_login = str(login).strip().lower()
        if not normalized_login:
            skipped.append(login)
            continue

        key = _normalize_text(data.get("key"), 5000)
        key_m = _normalize_text(data.get("key_m") or data.get("keym"), 5000)
        if not key:
            skipped.append(normalized_login)
            continue

        account = accounts_service.get_by_login(db, normalized_login, current_user.id)
        payload_data = {
            "login": normalized_login,
            "key": key,
            "keym": key_m or "",
        }

        if account is None:
            accounts_service.create(db, payload_data, current_user.id)
            created.append(normalized_login)
        else:
            accounts_service.update(db, account, {"key": key, "keym": key_m or ""})
            updated.append(normalized_login)

    now = datetime.now(timezone.utc)
    _touch_agent_status(
        db,
        current_user.id,
        now,
        config_synced=True,
        config_account_count=len(payload.accounts),
    )
    db.commit()
    from app.services.dashboard_service import dashboard_service

    dashboard_service.invalidate_live_cache(current_user.id)

    return {
        "synced_at": now.isoformat(),
        "created": created,
        "updated": updated,
        "skipped": skipped,
    }


@router.post("/ping")
def agent_ping(
    payload: AgentPingPayload | None = None,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    now = datetime.now(timezone.utc)
    _touch_agent_status(
        db,
        current_user.id,
        now,
        agent_version=payload.version if payload else None,
    )
    db.commit()
    return {"ok": True, "seen_at": now.isoformat()}


def _apply_agent_snapshot(snapshot: AgentLiveSnapshot, data: dict, now: datetime) -> None:
    x = _parse_int(data.get("x"))
    y = _parse_int(data.get("y"))

    snapshot.online = _parse_bool(data.get("online"))
    snapshot.server = _normalize_text(data.get("server"), 50)
    snapshot.map_id = _normalize_text(data.get("map"), 50)
    snapshot.map_name = _normalize_text(data.get("map_name") or data.get("mapName"), 100)
    snapshot.x = x
    snapshot.y = y
    snapshot.coordinate = _format_coordinate(x, y)

    snapshot.resets = _first_int(data, "reset", "resets")
    snapshot.level = _first_int(data, "level")
    snapshot.master_level = _first_int(data, "master_level", "masterLevel", "mlevel")
    snapshot.ruud = _first_int(data, "ruud")

    snapshot.guild = _normalize_text(data.get("guild"))
    snapshot.friends = _normalize_text(data.get("friends"))
    snapshot.locked = _parse_bool(data.get("locked"))
    snapshot.mail_subject = _normalize_text(data.get("mailSubject") or data.get("mail_subject"))
    snapshot.mail_date = _normalize_text(data.get("mailDate") or data.get("mail_date"), 100)
    snapshot.last_attack_at = _normalize_text(data.get("lastAttack") or data.get("last_attack_at"), 100)
    snapshot.last_attack_by = _normalize_text(data.get("lastAttackName") or data.get("last_attack_by"), 100)
    snapshot.last_death_at = _normalize_text(data.get("lastDeath") or data.get("last_death_at"), 100)
    snapshot.last_death_by = _normalize_text(data.get("lastDeathName") or data.get("last_death_by"), 100)
    snapshot.statistic_date = _normalize_text(data.get("statisticDate") or data.get("statistic_date"), 100)
    snapshot.statistic_last_level = _first_int(data, "statisticLastLevel", "statistic_last_level")
    snapshot.statistic_last_reset = _first_int(data, "statisticLastReset", "statistic_last_reset")
    snapshot.statistic_mode = _normalize_text(data.get("statisticMode") or data.get("statistic_mode"), 100)
    snapshot.statistic_offline_count = _first_int(data, "statisticOfflineCount", "statistic_offline_count")
    snapshot.source = "agent"
    snapshot.synced_at = now


@router.post("/sync")
def agent_sync(
    payload: AgentSyncPayload,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    updated = []
    skipped = []
    snapshots = []
    now = datetime.now(timezone.utc)
    _touch_agent_status(db, current_user.id, now)

    for login, data in payload.chars.items():
        normalized_login = login.lower()
        account = (
            db.query(Account)
            .filter(Account.user_id == current_user.id, Account.login == normalized_login)
            .first()
        )
        if not account:
            skipped.append(login)
            continue

        character = db.query(Character).filter(Character.account_id == account.id).first()
        if not character:
            skipped.append(login)
            continue

        changed = False
        reset = _first_int(data, "reset", "resets")
        if reset is not None and character.resets != reset:
            character.resets = reset
            changed = True

        level = _first_int(data, "level")
        if level is not None and character.level != level:
            character.level = level
            changed = True

        master_level = _first_int(data, "master_level", "masterLevel", "mlevel")
        if master_level is not None and character.master_level != master_level:
            character.master_level = master_level
            changed = True

        ruud = _first_int(data, "ruud")
        if ruud is not None and character.ruud != ruud:
            character.ruud = ruud
            changed = True

        server = data.get("server")
        if server:
            server_str = str(server)
            if account.last_known_server != server_str:
                account.last_known_server = server_str
                changed = True
            active_oa = (
                db.query(OffAttackSession)
                .filter(
                    OffAttackSession.account_id == account.id,
                    OffAttackSession.status == "active",
                )
                .first()
            )
            if active_oa and active_oa.last_server != server_str:
                active_oa.last_server = server_str

        snapshot = (
            db.query(AgentLiveSnapshot)
            .filter(
                AgentLiveSnapshot.user_id == current_user.id,
                AgentLiveSnapshot.account_id == account.id,
            )
            .first()
        )
        if snapshot is None:
            snapshot = AgentLiveSnapshot(
                user_id=current_user.id,
                account_id=account.id,
                character_id=character.id,
                login=normalized_login,
                synced_at=now,
            )
            db.add(snapshot)

        snapshot.character_id = character.id
        snapshot.login = normalized_login
        _apply_agent_snapshot(snapshot, data, now)
        snapshots.append(login)

        if changed:
            updated.append(login)

    db.commit()
    return {
        "synced_at": now.isoformat(),
        "updated": updated,
        "skipped": skipped,
        "snapshots": snapshots,
    }


# ── /agent/runtime-config ─────────────────────────────────────────────────────
# RVAs IL2CPP servidos centralmente: o agente busca ao iniciar e sobrepoe o
# DEFAULT_CONFIG embutido no .exe, sem precisar reembarcar a cada update do jogo.

@router.get("/runtime-config")
def get_runtime_config(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    import json

    raw = global_settings_service.get_value(db, "agent_memory_rvas")
    memory: dict = {}
    if raw:
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, dict):
            for key in ("type_info_rvas", "method_rvas"):
                value = parsed.get(key)
                if isinstance(value, dict) and value:
                    memory[key] = value
    return {"memory": memory}


# ── /agent/offattack/expired ──────────────────────────────────────────────────

@router.get("/offattack/expired")
def get_expired_offattacks(
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    # Import local: mesmo motivo do /agent/config (evita ciclo de import).
    from app.services.dashboard_service import dashboard_service

    # Exclui contas que já possuem uma sessão ativa — evita duplicidade
    # quando o relog criou nova sessão mas a antiga ainda está como "expired"
    active_account_ids = (
        db.query(OffAttackSession.account_id)
        .filter(OffAttackSession.status == "active")
        .subquery()
    )
    rows = (
        db.query(OffAttackSession, Account, Character)
        .join(Account, OffAttackSession.account_id == Account.id)
        .join(Character, Character.account_id == Account.id)
        .filter(
            OffAttackSession.status == "expired",
            Account.user_id == current_user.id,
            # Qualquer personagem EM USO (status_geral preenchido) deve relogar:
            # "em uso", "farm - *", "up" e tambem "santa". So fica de fora quem
            # nao esta em uso (status vazio = nao aparece no dashboard).
            Character.status_geral.isnot(None),
            Character.status_geral != "",
            ~Account.id.in_(active_account_ids),
            Account.relog_blocked == False,  # noqa: E712 -- nao relogar contas bloqueadas (VIP)
        )
        .order_by(OffAttackSession.ended_at.asc())
        .all()
    )

    return [
        {
            "offattack_id": oa.id,
            "account_id": account.id,
            "login": account.login,
            "character_nome": character.nome,
            "character_status": character.status_geral,
            "last_server": oa.last_server or account.last_known_server,
            "duration_hours": oa.duration_hours,
        }
        for oa, account, character in rows
        # Morreu desde a ultima vez online -> nao relogar (promessa do aviso
        # "morreu, nao vou relogar"); vale tambem para o gatilho de offattack.
        if not dashboard_service.offline_due_death(db, character.id)
    ]


# ── /agent/relog/confirm ──────────────────────────────────────────────────────

class RelogConfirmPayload(BaseModel):
    account_id: int
    success: bool
    server: str | None = None
    reason: str = Field(default="ok", max_length=100)


@router.post("/relog/confirm")
def confirm_relog(
    payload: RelogConfirmPayload,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    account = (
        db.query(Account)
        .filter(Account.id == payload.account_id, Account.user_id == current_user.id)
        .first()
    )
    if not account:
        return {"ok": False, "detail": "Conta não encontrada"}

    expired = (
        db.query(OffAttackSession)
        .filter(
            OffAttackSession.account_id == payload.account_id,
            OffAttackSession.status == "expired",
        )
        .order_by(OffAttackSession.ended_at.desc())
        .first()
    )

    if not expired:
        return {"ok": False, "detail": "Nenhum offattack expirado encontrado"}

    if payload.success:
        expired.status = "replaced"
        new_session = OffAttackSession(
            account_id=payload.account_id,
            duration_hours=expired.duration_hours,
            status="active",
            last_server=payload.server or expired.last_server,
        )
        db.add(new_session)
        db.commit()
        return {"ok": True, "detail": "Relog confirmado, novo offattack iniciado"}
    else:
        import logging as _logging
        _logging.getLogger(__name__).warning(
            "Relog falhou para conta %d: reason=%s", payload.account_id, payload.reason
        )
        return {"ok": False, "detail": f"Relog falhou ({payload.reason}) — sessão mantida como expirada"}


# ── /agent/account/event ──────────────────────────────────────────────────────

class AccountEventPayload(BaseModel):
    account_id: int | None = None
    login: str | None = None
    event: str = Field(max_length=50)  # no_vip | already_logged | login_failed | relog_started | low_zen
    detail: str = Field(default="", max_length=200)


@router.post("/account/event")
def account_event(
    payload: AccountEventPayload,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_identity),
):
    """O agente reporta um problema por conta; o backend avisa no Telegram e,
    em no_vip, bloqueia o relog ate o dono reconfigurar o VIP no site."""
    query = db.query(Account).filter(Account.user_id == current_user.id)
    if payload.account_id:
        account = query.filter(Account.id == payload.account_id).first()
    elif payload.login:
        account = query.filter(func.lower(Account.login) == payload.login.strip().lower()).first()
    else:
        account = None
    if not account:
        return {"ok": False, "detail": "Conta não encontrada"}

    event = (payload.event or "").strip().lower()
    if event == "no_vip":
        account.relog_blocked = True
        account.relog_blocked_reason = "vip_expired"
        db.commit()
        _send_user_telegram(
            db, current_user.id,
            f"⛔ VIP da conta <b>{account.login}</b> expirou — relog pausado até reconfigurar o VIP no site.",
        )
    elif event == "already_logged":
        _send_user_telegram(
            db, current_user.id,
            f"⚠️ Conta <b>{account.login}</b> já está logada em outro lugar — pulei o relog desta vez.",
        )
    elif event == "relog_started":
        # O agente vai relogar esta conta: a queda do processo antigo não deve
        # gerar "caiu (sem ser morte)". Sem Telegram — é só um marcador.
        account.relog_started_at = datetime.now(timezone.utc)
        db.commit()
    elif event == "login_failed":
        _send_user_telegram(
            db, current_user.id,
            f"❌ Não consegui logar a conta <b>{account.login}</b> ({payload.detail or 'falha no login'}).",
        )
    elif event == "low_zen":
        # O agente leu o ZEN do personagem abaixo do limiar (o char pode não conseguir
        # mover por falta de zen). Só avisa — o relog segue normal; o throttle é no agente.
        _send_user_telegram(
            db, current_user.id,
            f"💰 Conta <b>{account.login}</b> está com ZEN baixo: {payload.detail or '?'}.",
        )
    else:
        return {"ok": False, "detail": f"Evento desconhecido: {event}"}
    return {"ok": True}
