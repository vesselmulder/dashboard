"""Armazenamento local protegido pelo Windows/DPAPI.

Cifra dados (sessao do backend e senhas das contas) com a credencial do usuario
Windows logado, de modo que so esse usuario, nesta maquina, consegue ler. Sem
senha mestra: o proprio Windows e a chave. Em SO nao-Windows levanta erro, pois
o agente so roda no PC do dono com o jogo.
"""

from __future__ import annotations

import ctypes
import json
import os
from ctypes import wintypes
from pathlib import Path
from typing import Any

from .paths import data_file


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


_CRYPTPROTECT_UI_FORBIDDEN = 0x01

# Sessoes em "slots" independentes: a GUI e o orquestrador (subprocesso) usam
# arquivos diferentes para que o refresh rotativo (uso unico) de um NAO revogue
# o token do outro. Cada um tem sua propria RefreshSession no backend.
SLOT_GUI = "gui"
SLOT_ORCHESTRATOR = "orchestrator"
_SESSION_FILES = {
    SLOT_GUI: data_file("agent_session.bin"),
    SLOT_ORCHESTRATOR: data_file("agent_orchestrator_session.bin"),
}


def _session_file(slot: str) -> Path:
    return _SESSION_FILES.get(slot, _SESSION_FILES[SLOT_GUI])


def _to_blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data)
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer


def _from_blob(blob: _DataBlob) -> bytes:
    try:
        return ctypes.string_at(blob.pbData, blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob.pbData)


def protect(data: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError("Armazenamento seguro local requer Windows/DPAPI.")

    in_blob, _buffer = _to_blob(data)
    out_blob = _DataBlob()
    ok = ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(in_blob), None, None, None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError()
    return _from_blob(out_blob)


def unprotect(data: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError("Armazenamento seguro local requer Windows/DPAPI.")

    in_blob, _buffer = _to_blob(data)
    out_blob = _DataBlob()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError()
    return _from_blob(out_blob)


def save_json_file(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(protect(json.dumps(payload).encode("utf-8")))


def load_json_file(path: Path) -> dict[str, Any]:
    return json.loads(unprotect(path.read_bytes()).decode("utf-8"))


# ── Sessao do backend (apelido + refresh token; o codigo nunca e gravado) ──────

def save_session(api_url: str, name: str, refresh_token: str, slot: str = SLOT_GUI) -> None:
    save_json_file(
        _session_file(slot),
        {"api_url": api_url.rstrip("/"), "name": name, "refresh_token": refresh_token},
    )


def load_session(slot: str = SLOT_GUI) -> dict[str, str] | None:
    path = _session_file(slot)
    if not path.exists():
        return None
    try:
        data = load_json_file(path)
    except Exception:
        return None
    if not data.get("api_url") or not data.get("name") or not data.get("refresh_token"):
        return None
    return {
        "api_url": str(data["api_url"]).rstrip("/"),
        "name": str(data["name"]),
        "refresh_token": str(data["refresh_token"]),
    }


def delete_session(slot: str = SLOT_GUI) -> None:
    _session_file(slot).unlink(missing_ok=True)


def delete_all_sessions() -> None:
    """Apaga todos os slots (logout explicito)."""
    for path in _SESSION_FILES.values():
        path.unlink(missing_ok=True)
