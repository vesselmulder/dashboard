"""Store local de senhas das contas MEGAMU (login -> senha).

Decisao do dono: o backend NAO expoe senhas; o agente as guarda localmente e o
RelogBot as digita no login do jogo. No Windows usa DPAPI (secure_store). Fora do
Windows (apenas para desenvolvimento) cai num arquivo cifrado por Fernet com chave
gerada e guardada localmente. As chaves do dicionario sao o login em minusculas.
"""

from __future__ import annotations

import json
import logging
import os

from .paths import data_file
from . import secure_store

logger = logging.getLogger(__name__)

_CREDENTIALS_FILE = data_file("credentials.bin")
_FALLBACK_KEY_FILE = data_file("credentials.key")


def _use_dpapi() -> bool:
    return os.name == "nt"


def _fallback_fernet():
    from cryptography.fernet import Fernet

    if _FALLBACK_KEY_FILE.exists():
        key = _FALLBACK_KEY_FILE.read_bytes()
    else:
        key = Fernet.generate_key()
        _FALLBACK_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        _FALLBACK_KEY_FILE.write_bytes(key)
    return Fernet(key)


def load() -> dict[str, str]:
    if not _CREDENTIALS_FILE.exists():
        return {}
    try:
        if _use_dpapi():
            data = secure_store.load_json_file(_CREDENTIALS_FILE)
        else:
            data = json.loads(_fallback_fernet().decrypt(_CREDENTIALS_FILE.read_bytes()))
        return {str(login): str(senha) for login, senha in data.items()}
    except Exception:
        logger.warning("Nao foi possivel ler %s.", _CREDENTIALS_FILE.name)
        return {}


def save(creds: dict[str, str]) -> None:
    if _use_dpapi():
        secure_store.save_json_file(_CREDENTIALS_FILE, creds)
    else:
        _CREDENTIALS_FILE.parent.mkdir(parents=True, exist_ok=True)
        _CREDENTIALS_FILE.write_bytes(_fallback_fernet().encrypt(json.dumps(creds).encode("utf-8")))


def set_password(login: str, senha: str) -> None:
    creds = load()
    creds[login.strip().lower()] = senha
    save(creds)
    logger.info("Senha salva para: %s", login.strip().lower())


def remove(login: str) -> None:
    creds = load()
    creds.pop(login.strip().lower(), None)
    save(creds)


def get_password(login: str) -> str | None:
    return load().get(login.strip().lower())


def list_logins() -> list[str]:
    return sorted(load().keys())
