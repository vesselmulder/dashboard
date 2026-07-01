import json
import logging
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import sqlalchemy
from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.config import MEGAMU_CONFIG_FILE, MEGAMU_DASHBOARD_URL, MEGAMU_DASHBOARD_VERSION
from app.models.account import Account
from app.models.character import Character
from app.services.account_secrets import (
    account_has_secret,
    decrypt_account_secret,
    encrypt_plaintext_account_secrets,
)

logger = logging.getLogger(__name__)

CHARACTER_IN_USE_STATUS = "em uso"

FIXED_STATUSES = {"em uso", "up", "santa"}
FARM_PREFIX = "farm - "
SANTA_GROUP_CAPACITY = 5


class CharacterRegistryService:
    def _normalize_status(self, status: str | None):
        if not status:
            return None
        normalized = status.strip().lower()
        if normalized in FIXED_STATUSES:
            return normalized
        if normalized.startswith(FARM_PREFIX) and len(normalized) > len(FARM_PREFIX):
            return normalized
        return None

    def _normalize_santa_group(self, status_geral: str | None, santa_group):
        if status_geral != "santa" or santa_group in (None, ""):
            return None
        try:
            group = int(santa_group)
        except (TypeError, ValueError):
            return None
        return group if 1 <= group <= 99 else None

    def _ensure_santa_group_capacity(
        self,
        db: Session,
        user_id: int,
        santa_group: int | None,
        *,
        exclude_character_id: int | None = None,
    ) -> None:
        if santa_group is None:
            return

        query = db.query(func.count(Character.id)).filter(
            Character.user_id == user_id,
            func.lower(func.trim(Character.status_geral)) == "santa",
            Character.santa_group == santa_group,
        )
        if exclude_character_id is not None:
            query = query.filter(Character.id != exclude_character_id)

        if (query.scalar() or 0) >= SANTA_GROUP_CAPACITY:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Grupo SANTA {santa_group} ja tem {SANTA_GROUP_CAPACITY} personagens.",
            )

    def _serialize(self, character: Character, account: Account):
        return {
            "account_id": account.id,
            "character_id": character.id,
            "login": account.login,
            "has_senha": account_has_secret(account, "senha"),
            "has_key": account_has_secret(account, "key"),
            "has_keym": account_has_secret(account, "keym"),
            "has_email_recuperacao": account_has_secret(account, "email_recuperacao"),
            "vip_ativo": account.vip_ativo,
            "vip_expira_em": account.vip_expira_em,
            "account_observacoes": account.observacoes,
            "tags": account.tags,
            "offattack_duration_hours": account.offattack_duration_hours,
            "nome": character.nome,
            "classe": character.classe,
            "resets": character.resets,
            "level": character.level,
            "master_level": character.master_level,
            "ruud": character.ruud,
            "status_geral": self._normalize_status(character.status_geral),
            "santa_group": character.santa_group,
            "character_observacoes": character.observacoes,
        }

    def _base_query(self, db: Session, user_id: int):
        return (
            db.query(Character, Account)
            .join(Account, Character.account_id == Account.id)
            .filter(Account.user_id == user_id)
        )

    def get_multi(
        self,
        db: Session,
        user_id: int,
        skip: int = 0,
        limit: int = 100,
        search: str | None = None,
        classe: str | None = None,
        status_geral: str | None = None,
        vip_ativo: bool | None = None,
    ):
        query = self._base_query(db, user_id)

        if search:
            normalized = f"%{search.strip().lower()}%"
            query = query.filter(
                or_(
                    func.lower(Character.nome).like(normalized),
                    func.lower(Account.login).like(normalized),
                )
            )
        if classe:
            query = query.filter(Character.classe == classe)
        normalized_status = self._normalize_status(status_geral)
        if normalized_status:
            query = query.filter(func.lower(func.trim(Character.status_geral)) == normalized_status)
        if vip_ativo is not None:
            query = query.filter(Account.vip_ativo == vip_ativo)

        rows = query.order_by(
            func.regexp_replace(func.lower(Character.nome), r"\d+", "", "g").asc(),
            func.cast(
                func.nullif(func.regexp_replace(func.lower(Character.nome), r"\D+", "", "g"), ""),
                sqlalchemy.Integer,
            ).asc().nullsfirst(),
            func.lower(Character.nome).asc(),
        ).offset(skip).limit(limit).all()
        self._encrypt_plaintext_rows(db, rows)
        return [self._serialize(character, account) for character, account in rows]

    def get_pair(self, db: Session, character_id: int, user_id: int):
        return (
            self._base_query(db, user_id)
            .filter(Character.id == character_id)
            .first()
        )

    def get(self, db: Session, character_id: int, user_id: int):
        row = self.get_pair(db, character_id, user_id)
        if not row:
            return None
        character, account = row
        if encrypt_plaintext_account_secrets(account):
            db.add(account)
            db.commit()
            db.refresh(account)
        return self._serialize(character, account)

    def create(self, db: Session, obj_in: dict, user_id: int):
        # Secrets (senha/key/keym) nao vem mais do site; o agente os preenche.
        account = Account(
            user_id=user_id,
            login=obj_in["login"],
            vip_ativo=obj_in.get("vip_ativo", False),
            vip_expira_em=obj_in.get("vip_expira_em"),
            observacoes=obj_in.get("account_observacoes"),
            tags=obj_in.get("tags"),
            offattack_duration_hours=obj_in.get("offattack_duration_hours"),
        )
        db.add(account)
        db.flush()

        status_geral = self._normalize_status(obj_in.get("status_geral"))
        santa_group = self._normalize_santa_group(status_geral, obj_in.get("santa_group"))
        self._ensure_santa_group_capacity(db, user_id, santa_group)

        character = Character(
            user_id=user_id,
            account_id=account.id,
            nome=obj_in["nome"],
            classe=obj_in["classe"],
            resets=obj_in.get("resets", 0),
            level=obj_in.get("level", 1),
            master_level=obj_in.get("master_level", 0),
            ruud=obj_in.get("ruud", 0),
            status_geral=status_geral,
            santa_group=santa_group,
            observacoes=obj_in.get("character_observacoes"),
        )
        db.add(character)
        db.commit()
        db.refresh(account)
        db.refresh(character)
        return self._serialize(character, account)

    def create_for_account(self, db: Session, account: Account, obj_in: dict, user_id: int):
        """Cria apenas o personagem vinculado a uma conta já existente."""
        from app.models.character import Character as CharacterModel
        existing_char = db.query(CharacterModel).filter(CharacterModel.account_id == account.id).first()
        if existing_char:
            raise HTTPException(status_code=409, detail="Esta conta já está vinculada a um personagem")
        status_geral = self._normalize_status(obj_in.get("status_geral"))
        santa_group = self._normalize_santa_group(status_geral, obj_in.get("santa_group"))
        self._ensure_santa_group_capacity(db, user_id, santa_group)

        character = CharacterModel(
            user_id=user_id,
            account_id=account.id,
            nome=obj_in["nome"],
            classe=obj_in["classe"],
            resets=obj_in.get("resets", 0),
            level=obj_in.get("level", 1),
            master_level=obj_in.get("master_level", 0),
            ruud=obj_in.get("ruud", 0),
            status_geral=status_geral,
            santa_group=santa_group,
            observacoes=obj_in.get("character_observacoes"),
        )
        db.add(character)
        db.commit()
        db.refresh(account)
        db.refresh(character)
        return self._serialize(character, account)

    def update(self, db: Session, character: Character, account: Account, obj_in: dict):
        # Secrets removidos do site (geridos pelo agente). So metadados aqui.
        account_field_map = {
            "login": "login",
            "vip_ativo": "vip_ativo",
            "vip_expira_em": "vip_expira_em",
            "account_observacoes": "observacoes",
            "tags": "tags",
            "offattack_duration_hours": "offattack_duration_hours",
        }
        character_field_map = {
            "nome": "nome",
            "classe": "classe",
            "resets": "resets",
            "level": "level",
            "master_level": "master_level",
            "ruud": "ruud",
            "status_geral": "status_geral",
            "santa_group": "santa_group",
            "character_observacoes": "observacoes",
        }

        next_status = self._normalize_status(obj_in["status_geral"]) if "status_geral" in obj_in else self._normalize_status(character.status_geral)
        next_santa_group = self._normalize_santa_group(
            next_status,
            obj_in["santa_group"] if "santa_group" in obj_in else character.santa_group,
        )
        self._ensure_santa_group_capacity(
            db,
            character.user_id,
            next_santa_group,
            exclude_character_id=character.id,
        )

        for payload_field, model_field in account_field_map.items():
            if payload_field in obj_in:
                setattr(account, model_field, obj_in[payload_field])

        for payload_field, model_field in character_field_map.items():
            if payload_field in obj_in:
                value = obj_in[payload_field]
                if payload_field == "status_geral":
                    value = next_status
                elif payload_field == "santa_group":
                    value = next_santa_group
                setattr(character, model_field, value)

        if "status_geral" in obj_in and "santa_group" not in obj_in:
            character.santa_group = next_santa_group

        db.add(account)
        db.add(character)
        db.commit()
        db.refresh(account)
        db.refresh(character)
        return self._serialize(character, account)

    def remove(self, db: Session, character_id: int, user_id: int):
        row = self.get_pair(db, character_id, user_id)
        if not row:
            return None
        character, account = row
        payload = self._serialize(character, account)
        db.delete(account)
        db.commit()
        return payload

    def sync_from_megamu(self, db: Session, user_id: int):
        synced_at = datetime.now(timezone.utc).isoformat()
        updated: list[str] = []
        skipped: list[str] = []

        pairs = self._base_query(db, user_id).order_by(Character.nome.asc()).all()
        self._encrypt_plaintext_rows(db, pairs)

        if not pairs:
            return {"synced_at": synced_at, "updated": [], "skipped": [], "error": None}

        launcher_accounts = self._read_launcher_accounts()
        pending: list[tuple[Character, str, dict]] = []

        for character, account in pairs:
            normalized_login = account.login.strip().lower() if account.login else ""
            launcher = launcher_accounts.get(normalized_login)

            account_key = decrypt_account_secret(account, "key")
            account_keym = decrypt_account_secret(account, "keym")

            if not launcher and account_key:
                launcher = {
                    "login": account.login,
                    "key": account_key,
                    "key_m": account_keym or "",
                }

            if not launcher:
                skipped.append(account.login)
                continue

            pending.append((character, account.login, launcher))

        if not pending:
            return {"synced_at": synced_at, "updated": [], "skipped": skipped, "error": None}

        accounts_payload = [item[2] for item in pending]
        dashboard_chars, fetch_error = self._fetch_dashboard_chars(accounts_payload)

        if fetch_error:
            return {"synced_at": synced_at, "updated": [], "skipped": skipped, "error": fetch_error}

        has_changes = False

        for character, login, launcher in pending:
            normalized_login = login.strip().lower()
            char_data = dashboard_chars.get(normalized_login)

            if not isinstance(char_data, dict) or not char_data:
                skipped.append(login)
                continue

            megamu_reset = self._parse_int(char_data.get("reset"))
            if megamu_reset is not None and character.resets != megamu_reset:
                character.resets = megamu_reset
                updated.append(login)
                has_changes = True

        if has_changes:
            db.commit()

        return {"synced_at": synced_at, "updated": updated, "skipped": skipped, "error": None}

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
            str(login).strip().lower(): str(value)
            for login, value in accounts_m.items()
            if str(login).strip().lower()
        }

        launcher_accounts = {}
        for login, key in accounts.items():
            normalized = str(login).strip().lower()
            if not normalized:
                continue
            launcher_accounts[normalized] = {
                "login": str(login),
                "key": str(key),
                "key_m": normalized_accounts_m.get(normalized, ""),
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
            with urlopen(request, timeout=15) as response:
                parsed = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, OSError, json.JSONDecodeError) as exc:
            logger.warning("Falha ao consultar dashboard MEGAMU no sync: %s", exc)
            return {}, "Falha ao consultar o dashboard do MEGAMU"

        chars = parsed.get("chars") or {}
        normalized_chars = {
            str(login).strip().lower(): char_data
            for login, char_data in chars.items()
            if str(login).strip().lower()
        }
        return normalized_chars, None

    def _encrypt_plaintext_rows(self, db: Session, rows: list[tuple[Character, Account]]) -> None:
        changed = False
        for _character, account in rows:
            changed = encrypt_plaintext_account_secrets(account) or changed
        if changed:
            db.commit()
            for _character, account in rows:
                db.refresh(account)

    def _parse_int(self, value):
        if value is None:
            return None
        try:
            return int(str(value).strip())
        except (TypeError, ValueError):
            return None


character_registry_service = CharacterRegistryService()
