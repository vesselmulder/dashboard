from collections import deque
from time import monotonic

from fastapi import HTTPException, Request, status

from app.core.config import TRUSTED_PROXY_COUNT


class InMemoryRateLimiter:
    """Rate limiter em memória com sliding window.

    LIMITAÇÃO: funciona apenas em instância única. Para deploy multi-réplica,
    substituir por implementação baseada em Redis (ex: slowapi + redis-py).
    """

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = {}

    def check(self, key: str, *, limit: int, window_seconds: int) -> None:
        now = monotonic()
        bucket = self._buckets.get(key)

        if bucket is not None:
            # Remove entradas fora da janela
            while bucket and now - bucket[0] >= window_seconds:
                bucket.popleft()
            # Libera bucket vazio para evitar crescimento ilimitado de memória
            if not bucket:
                del self._buckets[key]
                bucket = None

        if bucket is None:
            bucket = deque()
            self._buckets[key] = bucket

        if len(bucket) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Muitas tentativas. Aguarde alguns minutos e tente novamente.",
            )

        bucket.append(now)


def _get_client_ip(request: Request) -> str:
    """Extrai o IP real do cliente com base na configuração de proxies confiáveis.

    Quando TRUSTED_PROXY_COUNT = 0 (padrão), usa apenas o IP direto da conexão
    TCP — não confia em nenhum header X-Forwarded-For, impedindo spoofing.

    Quando TRUSTED_PROXY_COUNT = N > 0, lê X-Forwarded-For e descarta os N IPs
    mais à direita (adicionados pelos proxies confiáveis). O primeiro IP não
    controlado pelo proxy é usado como IP do cliente — não pode ser forjado se o
    número de proxies confiáveis estiver correto.

    Exemplo Railway (TRUSTED_PROXY_COUNT=1):
      X-Forwarded-For: <ip-real-cliente>, <ip-load-balancer>
      Resultado: <ip-real-cliente>
    """
    if TRUSTED_PROXY_COUNT > 0:
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            ips = [ip.strip() for ip in forwarded_for.split(",") if ip.strip()]
            if ips:
                # Pega o IP imediatamente antes dos N proxies confiáveis
                idx = max(0, len(ips) - TRUSTED_PROXY_COUNT - 1)
                return ips[idx]

    if request.client:
        return request.client.host

    return "unknown"


def rate_limit_key(request: Request, action: str, identity: str | None = None) -> str:
    ip = _get_client_ip(request)
    normalized_identity = (identity or "").strip().lower()
    return f"{action}:{ip}:{normalized_identity}"


rate_limiter = InMemoryRateLimiter()
