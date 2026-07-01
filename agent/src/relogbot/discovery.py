"""URL do backend — resolvida automaticamente, sem o usuario digitar.

O backend tem dominio proprio e estavel (megamanager.com.br), entao a URL fica
embutida. O usuario nao configura nada. Ainda da para sobrepor por ambiente
(dev/staging) via `backend.api_url` no config ou a env `MEGAMU_API_URL`.

Prioridade em `resolve_api_url`:
  1. override explicito (config `backend.api_url` ou env MEGAMU_API_URL) — dev/staging;
  2. URL embutida do dominio proprio (PRIMARY_API_URL);
  3. fallback para a URL do Railway, caso o dominio proprio esteja fora.
"""

from __future__ import annotations

import logging
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

# Dominio proprio (estavel). Trocar aqui caso mude no futuro.
PRIMARY_API_URL = "https://megamanager.com.br"
# Fallback caso o dominio proprio esteja temporariamente fora.
FALLBACK_API_URL = "https://megamu-manager-app-production.up.railway.app"

# TTL do cache: sem isso, um processo longo (orquestrador 24/7) que caiu no
# fallback ficaria PRESO nele para sempre, mesmo o dominio proprio voltando. Com
# TTL, a proxima resolucao apos a expiracao re-sonda e volta ao primario.
_CACHE_TTL = 300.0
_cache: str | None = None
_cache_at: float = 0.0


def _is_valid_url(value: str | None) -> bool:
    if not value:
        return False
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _is_reachable(base_url: str, timeout: float) -> bool:
    # UA de navegador: o dominio atras de CDN/WAF rejeita o urllib padrao (403).
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MEGAMU-Agent/1.0"}
    try:
        req = urllib.request.Request(f"{base_url.rstrip('/')}/health", headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except urllib.error.HTTPError as exc:
        return exc.code < 500  # respondeu (ex.: 401/404) = alcancavel
    except Exception:
        return False


def resolve_api_url(override: str | None = None, timeout: float = 5.0, force: bool = False) -> str:
    """Resolve a URL do backend (override > dominio proprio > fallback Railway)."""
    global _cache, _cache_at

    override = (override or os.environ.get("MEGAMU_API_URL") or "").strip().rstrip("/")
    # Override so vale para dev/staging (URL diferente das embutidas). Versoes
    # antigas da GUI "pinavam" a URL resolvida no config.json; se o valor e uma
    # das URLs embutidas, nao e um override de verdade — segue a descoberta,
    # senao o fallback ficaria desativado para sempre.
    if _is_valid_url(override) and override not in {PRIMARY_API_URL, FALLBACK_API_URL}:
        return override

    if _cache and not force and (time.monotonic() - _cache_at) < _CACHE_TTL:
        return _cache

    # Usa o dominio proprio; so cai no fallback se ele estiver claramente fora.
    if _is_reachable(PRIMARY_API_URL, timeout):
        _cache = PRIMARY_API_URL
        _cache_at = time.monotonic()
    elif _is_reachable(FALLBACK_API_URL, timeout):
        logger.info("Dominio proprio fora; usando fallback Railway.")
        _cache = FALLBACK_API_URL
        _cache_at = time.monotonic()
    else:
        # Sem rede no momento: assume o dominio proprio SEM cachear, para a
        # proxima chamada repetir a descoberta (e poder usar o fallback).
        return PRIMARY_API_URL
    return _cache
