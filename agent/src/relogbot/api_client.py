"""Cliente HTTP do backend Dashboard (stdlib urllib, sem dependencia nova).

Autentica por apelido + codigo do dono, guarda os tokens e, quando uma chamada
responde 401, tenta um refresh e repete a requisicao uma vez. O backend escopa
tudo por usuario a partir do Bearer token; o agente nunca envia user_id.
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

# O backend fica atras de CDN/WAF (Cloudflare) que bloqueia o User-Agent padrao do
# urllib ("Python-urllib") com 403. Enviamos um UA de navegador para ser aceito.
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MEGAMU-Agent/1.0"


class ApiError(RuntimeError):
    """Erro de chamada ao backend, ja com mensagem amigavel."""

    def __init__(
        self, message: str, status: int | None = None, retry_after: float | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        # Segundos a aguardar antes de tentar de novo (do header Retry-After em 429).
        # O orquestrador honra isso no seu backoff. None = sem indicacao do servidor.
        self.retry_after = retry_after


def _uses_safe_transport(base_url: str) -> bool:
    """So aceita http puro em localhost; remoto exige HTTPS."""
    parsed = urlparse(base_url)
    if parsed.scheme == "https":
        return True
    return parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}


def _parse_retry_after(exc: urllib.error.HTTPError) -> float | None:
    """Le o header Retry-After (segundos ou data HTTP) de uma resposta 429."""
    try:
        raw = exc.headers.get("Retry-After")
    except Exception:
        raw = None
    if not raw:
        return None
    raw = str(raw).strip()
    if raw.isdigit():
        return float(raw)
    try:  # data HTTP -> segundos a partir de agora (best-effort)
        import time as _time
        from email.utils import parsedate_to_datetime

        return max(0.0, parsedate_to_datetime(raw).timestamp() - _time.time())
    except Exception:
        return None


def _friendly_error(status: int, detail: str) -> str:
    if status == 401:
        return detail or "Apelido ou codigo incorretos."
    if status == 403:
        return detail or "Acesso recusado pelo servidor."
    if status == 404:
        return "Rota nao encontrada. Confira a URL do app (backend.api_url)."
    if status == 429:
        return "Muitas tentativas. Aguarde alguns minutos e tente novamente."
    if status >= 500:
        return "Servidor respondeu com erro interno. Tente novamente em instantes."
    return detail or f"Servidor recusou a requisicao (HTTP {status})."


class ApiClient:
    def __init__(
        self,
        base_url: str,
        name: str | None = None,
        code: str | None = None,
        refresh_token: str | None = None,
        on_token_update: Callable[[str], None] | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.name = name
        self.code = code
        self.access_token: str | None = None
        self.refresh_token: str | None = refresh_token
        self.on_token_update = on_token_update
        self.timeout = timeout
        # O refresh token e de uso unico no backend: duas threads (a GUI usa o
        # mesmo cliente em threads de rede) renovando ao mesmo tempo derrubariam
        # a sessao. O lock serializa o refresh.
        self._refresh_lock = threading.Lock()
        if not _uses_safe_transport(self.base_url):
            raise ApiError("URL insegura: use HTTPS para conectar ao servidor remoto.")

    # ── transporte ────────────────────────────────────────────────────────────
    def _raw_request(self, method: str, path: str, body: dict | None, auth: bool) -> Any:
        url = f"{self.base_url}{path}"
        data = None
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if auth and self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = resp.read()
                if not payload:
                    return None
                return json.loads(payload.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                parsed = json.loads(exc.read().decode("utf-8"))
                if isinstance(parsed, dict) and isinstance(parsed.get("detail"), str):
                    detail = parsed["detail"]
            except Exception:
                pass
            retry_after = _parse_retry_after(exc) if exc.code == 429 else None
            raise ApiError(
                _friendly_error(exc.code, detail), status=exc.code, retry_after=retry_after
            ) from exc
        except urllib.error.URLError as exc:
            raise ApiError(f"Falha de conexao com o servidor: {exc.reason}") from exc
        except (TimeoutError, OSError) as exc:
            # Timeout de LEITURA (resposta) e outros erros de socket vem como
            # TimeoutError/OSError cru (nao URLError). Sem este catch, eles vazam
            # do _request e derrubam o agente 24/7. URLError ja foi tratado acima.
            raise ApiError(f"Falha de conexao com o servidor (timeout/rede): {exc}") from exc

    def _request(self, method: str, path: str, body: dict | None = None) -> Any:
        """Chamada autenticada com retry unico apos refresh em 401."""
        try:
            return self._raw_request(method, path, body, auth=True)
        except ApiError as exc:
            if exc.status == 401 and self._refresh():
                return self._raw_request(method, path, body, auth=True)
            raise

    def _store_tokens(self, data: Any) -> None:
        if (
            not isinstance(data, dict)
            or not data.get("access_token")
            or not data.get("refresh_token")
        ):
            raise ApiError("Resposta de autenticacao invalida do servidor.")
        self.access_token = data["access_token"]
        self.refresh_token = data["refresh_token"]
        if self.on_token_update and self.refresh_token:
            self.on_token_update(self.refresh_token)

    # ── autenticacao ────────────────────────────────────────────────────────────
    def login(self) -> bool:
        """Loga por apelido+codigo; se faltar o codigo, tenta o refresh token."""
        if not self.code:
            return self._refresh()
        data = self._raw_request("POST", "/auth/login", {"name": self.name, "code": self.code}, auth=False)
        self._store_tokens(data)
        self.code = None  # nao mantem o codigo em memoria depois do login
        # Mensagem visivel ao usuario (a GUI tambem usa para marcar backend OK).
        logging.getLogger("relogbot.user").info("Login no backend realizado com sucesso.")
        return True

    def _refresh(self) -> bool:
        stale_access = self.access_token
        with self._refresh_lock:
            # Outra thread acabou de renovar enquanto esperavamos o lock: o access
            # token ja e outro, nao precisa (nem pode) refazer o refresh.
            if self.access_token and self.access_token != stale_access:
                return True
            if not self.refresh_token:
                return False
            try:
                data = self._raw_request(
                    "POST", "/auth/refresh", {"refresh_token": self.refresh_token}, auth=False
                )
                self._store_tokens(data)
            except ApiError:
                return False
            return True

    def spawn_session(self) -> str:
        """Cunha uma sessao independente no backend e retorna o refresh token dela.

        Usa o Bearer atual (sessao viva); NAO sobrescreve os tokens deste cliente,
        pois a nova sessao pertence a outro slot (ex.: o orquestrador).
        """
        data = self._request("POST", "/auth/spawn-session", {})
        token = (data or {}).get("refresh_token")
        if not token:
            raise ApiError("Servidor nao retornou refresh token para a nova sessao.")
        return str(token)

    def logout(self) -> None:
        if not self.refresh_token:
            return
        try:
            self._raw_request("POST", "/auth/logout", {"refresh_token": self.refresh_token}, auth=False)
        except ApiError:
            pass

    # ── rotas do agente ──────────────────────────────────────────────────────────
    def ping(self, version: str | None = None) -> dict:
        return self._request("POST", "/agent/ping", {"version": version} if version else {})

    def push_config(self, accounts: dict) -> dict:
        return self._request("POST", "/agent/config", {"accounts": accounts})

    def get_expired_offattacks(self) -> list[dict]:
        return self._request("GET", "/agent/offattack/expired")

    def get_live(self) -> dict:
        return self._request("GET", "/dashboard/live")

    def get_runtime_config(self) -> dict:
        """RVAs IL2CPP servidos pelo backend (override do DEFAULT_CONFIG local)."""
        return self._request("GET", "/agent/runtime-config")

    def push_runtime_config(self, memory: dict) -> dict:
        """Publica os RVAs (bloco memory.*) no backend. Requer ser admin."""
        return self._request("PUT", "/admin/agent-rvas", {
            "type_info_rvas": memory.get("type_info_rvas", {}),
            "method_rvas": memory.get("method_rvas", {}),
        })

    def confirm_relog(self, account_id: int, success: bool, server: str | None = None, reason: str = "ok") -> dict:
        return self._request("POST", "/agent/relog/confirm", {
            "account_id": account_id,
            "success": success,
            "server": server,
            "reason": reason,
        })

    def report_account_event(self, account_id: int | None, login: str | None, event: str, detail: str = "") -> dict:
        """Reporta um evento por conta (no_vip, already_logged, login_failed,
        relog_started).

        O backend usa para avisar no Telegram e, em no_vip, bloquear o relog ate
        o VIP ser reconfigurado no site. relog_started so marca o inicio do relog
        (suprime o aviso "caiu sem ser morte" da queda provocada pelo relog).
        """
        return self._request("POST", "/agent/account/event", {
            "account_id": account_id,
            "login": login,
            "event": event,
            "detail": detail,
        })
