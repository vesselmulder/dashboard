"""Publica os RVAs IL2CPP locais no backend (PUT /admin/agent-rvas).

Usado pelo subcomando `push-rvas` (CLI) e pelo script scripts/push_rvas.py. A
máquina do dono que já funciona tem os RVAs corretos no config.json; publicá-los
faz todos os agentes passarem a usá-los, sem reembarcar o .exe.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from . import discovery, secure_store
from .api_client import ApiClient, ApiError

logger = logging.getLogger(__name__)


def _memory_from_path(path: str) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return (data or {}).get("memory", {}) or {}


def _build_client(config: Any) -> ApiClient:
    """Autentica reusando a sessão salva (GUI ou orquestrador) ou name/code do config."""
    api_url = discovery.resolve_api_url(config.get("backend.api_url", "")).rstrip("/")
    for slot in (secure_store.SLOT_GUI, secure_store.SLOT_ORCHESTRATOR):
        session = secure_store.load_session(slot=slot)
        if not session:
            continue
        name = session["name"]
        client = ApiClient(
            api_url, name=name, refresh_token=session["refresh_token"],
            # O refresh token e de USO UNICO no backend: logar com a sessao salva a
            # rotaciona. Sem persistir o token novo, o push-rvas invalidaria a
            # sessao da GUI/orquestrador (re-login forcado na proxima abertura).
            on_token_update=lambda tok, s=slot, n=name: secure_store.save_session(
                api_url, n, tok, slot=s
            ),
        )
        try:
            if client.login():
                return client
        except ApiError:
            continue
    name = str(config.get("backend.name", "") or "").strip()
    code = str(config.get("backend.code", "") or "").strip()
    if not name or not code:
        raise ApiError(
            "Sem sessão salva e sem backend.name/backend.code no config.json. "
            "Faça login pela GUI antes de publicar os RVAs."
        )
    client = ApiClient(api_url, name=name, code=code)
    client.login()
    return client


def publish_rvas(config: Any, *, source_path: str | None = None, dry_run: bool = False) -> int:
    """Lê os RVAs (do config ou de --from) e publica no backend. Retorna exit code."""
    memory = _memory_from_path(source_path) if source_path else (config.get("memory", {}) or {})
    type_info = memory.get("type_info_rvas") or {}
    method = memory.get("method_rvas") or {}
    if not type_info:
        print("Nenhum type_info_rvas encontrado para publicar.")
        return 2

    print("RVAs a publicar:")
    print(json.dumps({"type_info_rvas": type_info, "method_rvas": method}, indent=2))
    if dry_run:
        print("(--dry-run: nada enviado.)")
        return 0

    try:
        client = _build_client(config)
        client.push_runtime_config(memory)
    except ApiError as exc:
        if getattr(exc, "status", None) == 403:
            print("Erro: apenas administradores podem publicar RVAs.")
        else:
            print(f"Erro ao publicar RVAs: {exc}")
        return 1
    print("RVAs publicados no backend. Os agentes vão usá-los no próximo início.")
    return 0
