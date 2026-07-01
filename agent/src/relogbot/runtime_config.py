"""Aplica config servida pelo backend (RVAs IL2CPP) sobre o config local.

O agente lê a memória do jogo via RVAs que mudam a cada update do MEGAMU. Em vez
de depender só do DEFAULT_CONFIG embutido no .exe, o backend serve os RVAs do build
atual (GET /agent/runtime-config); aqui eles são mesclados no bloco `memory` do
config local, cobrindo todos os caminhos (agent/run/inspect/Testar).
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

_RVA_KEYS = ("type_info_rvas", "method_rvas")


def merge_runtime_memory(config_data: dict[str, Any], runtime: dict | None) -> bool:
    """Mescla os RVAs do backend no `memory` do config local. Retorna True se mudou."""
    memory = (runtime or {}).get("memory") or {}
    if not isinstance(memory, dict):
        return False
    target = config_data.setdefault("memory", {})
    changed = False
    for key in _RVA_KEYS:
        incoming = memory.get(key)
        if not isinstance(incoming, dict) or not incoming:
            continue
        try:
            normalized = {str(k): int(v) for k, v in incoming.items()}
        except (TypeError, ValueError):
            continue
        # União por chave (não substituição): o backend vence nas chaves que ele
        # serve, mas chaves SÓ no DEFAULT embutido (ex.: um método novo do .exe que
        # o backend ainda não publicou) sobrevivem — senão o merge as apagaria e o
        # method_address falharia. update_rvas/push_rvas mantêm o backend completo.
        current = target.get(key)
        current = dict(current) if isinstance(current, dict) else {}
        merged = {**current, **normalized}
        if current != merged:
            target[key] = merged
            changed = True
    return changed


def fetch_and_merge(config_data: dict[str, Any], client: Any) -> bool:
    """Busca os RVAs no backend e mescla no config local (best-effort).

    Falhas (offline, sem valor, sem permissão) são silenciosas: o agente segue com
    os RVAs locais/DEFAULT_CONFIG. Retorna True se algo mudou.
    """
    try:
        runtime = client.get_runtime_config()
    except Exception as exc:  # ApiError ou rede: nao derruba o fluxo
        logger.debug("Nao foi possivel buscar runtime-config do backend: %s", exc)
        return False
    changed = merge_runtime_memory(config_data, runtime)
    if changed:
        logger.info("RVAs IL2CPP atualizados a partir do backend.")
    return changed
