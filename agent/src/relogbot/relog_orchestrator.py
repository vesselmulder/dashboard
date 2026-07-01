"""O cerebro do agente: liga o backend Dashboard ao motor de relog.

Ciclo continuo:
  - autentica (sessao salva ou apelido+codigo do config.json) e renova tokens;
  - periodicamente sincroniza as contas do config.ini (POST /agent/config) e
    sinaliza presenca (POST /agent/ping);
  - identifica QUAIS contas relogar a partir do backend (o dono nao precisa
    configurar conta nenhuma a mao):
      * Gatilho 1 -- offattack vencido: GET /agent/offattack/expired. Em sucesso,
        confirma com POST /agent/relog/confirm (reinicia o offattack).
      * Gatilho 2 -- caiu offline sem ser por morte: derivado de GET /dashboard/live
        (offattack ativo + online=false por 2+ leituras seguidas + last_death_at
        inalterado; se a morte mudou, NAO reloga).
  - para cada conta, monta uma config derivada da base e chama LoginAutomation.
"""

from __future__ import annotations

import copy
import json
import logging
import random
import sys
from datetime import datetime
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from . import credentials, megamu_config, secure_store
from .api_client import ApiClient, ApiError
from .config_manager import AppConfig
from .login_automation import LoginAutomation

logger = logging.getLogger(__name__)

AGENT_VERSION = "1.0.0"

SYNC_INTERVAL = 15.0          # sincroniza contas do config.ini
PING_INTERVAL = 60.0          # heartbeat de presenca
LIVE_INTERVAL = 30.0          # passada de relog (offattack vencido + quedas offline)
REAUTH_INTERVAL = 60.0        # throttle de re-login apos sessao revogada (rate limit)
LOOP_TICK = 5.0              # granularidade do loop
RELOG_GAP_SECONDS = 0.5      # respiro entre contas na fila (configuravel)
MAX_RELOG_RETRIES = 2        # tentativas por conta antes de desistir
DEFAULT_OFFLINE_READS = 2    # leituras seguidas offline antes de relogar (gatilho 2)
MAX_PROBLEMATIC_RELOGS = 2   # relogs por conta nesta execucao antes de marcar problematica
RELOG_STABLE_SECONDS = 600.0   # online continuo apos relog para considerar consolidado
PROBLEMATIC_RETRY_SECONDS = 1800.0  # cooldown entre retentativas de conta problematica
KILL_WAIT_SECONDS = 4.0      # teto da espera ativa pelo fim do processo do jogo
BACKEND_BACKOFF_MAX = 300.0  # teto do backoff exponencial em erro de backend (rede/5xx/429)
BACKEND_BACKOFF_JITTER = 30.0  # jitter (s) somado ao backoff (evita thundering herd entre agentes)
SESSION_LOST_THRESHOLD = 5   # reautenticacoes falhas seguidas antes de declarar "sessao perdida"
SESSION_LOST_REAUTH_INTERVAL = 300.0  # reauth lento apos a sessao ser declarada perdida
STATE_FILE = "relog_state.json"  # persiste quarentena/hold entre restarts (sobrevive ao auto-restart)
HEARTBEAT_INTERVAL = 15.0    # batimento no stdout p/ a GUI detectar subprocesso travado/congelado
URL_RECHECK_INTERVAL = 300.0  # re-resolve a URL do backend (failover que se recupera para o primario)
SATURATION_CAPTURE_THRESHOLD = 10.0  # "catch" do hijack acima disso = contencao real (s). 10s
# fica ACIMA do baseline benigno das telas de menu (catch 3-6s, main thread ociosa, NAO saturacao)
# e abaixo do teto de 15s do catch antes de crashar. 3s disparava falso positivo em quase todo relog.
SATURATION_DELAY_MAX = 120.0  # teto do atraso adaptativo entre relogs sob saturacao


class RelogOrchestrator:
    def __init__(self, config: AppConfig, logger: logging.Logger | None = None) -> None:
        self.config = config
        self.logger = logger or logging.getLogger(__name__)
        # Log "limpo" para o usuario (vai para o console/GUI e tambem o arquivo);
        # o restante (self.logger) so vai ao arquivo detalhado. Ver logger.py.
        from .logger import get_user_logger
        self.user_logger = get_user_logger()
        self._stop = threading.Event()
        # Pid do cliente do jogo que ESTE agente abriu. O agente só lê/fecha este
        # pid — nunca toca em outro MEGAMU (ex.: o cliente que o usuário abriu para
        # jogar). Persiste entre relogs do loop (reaproveitamento do cliente).
        self._game_pid: int | None = None
        # Tally de desfechos das TENTATIVAS de relog na sessão (por categoria do
        # result_reason: ok | crash | stall | stuck | ui_timeout | safezone |
        # parking_failed | error | ...). Logado periodicamente p/ ver a saúde do agente
        # de relance (taxa de crash recuperado vs falha de lógica real).
        self._relog_tally: dict[str, int] = {}
        # Mapa santa_group -> [nicks] da última passada do /dashboard/live. Usado p/ DAR PT:
        # ao relogar, o char convida os outros nicks do MESMO santa_group. Reconstruído a cada
        # passada offline (tem a lista completa). Ver _party_mates_for / _account_config.
        self._santa_group_nicks: dict[int, list[str]] = {}
        # Quais nicks JÁ estão na PT de cada grupo santa (agregado das leituras read_party() dos
        # chars a cada relog). O char que vai pedir PT mira PRIMEIRO um destes (entra na PT
        # existente em vez de formar paralela). Best-effort/heurístico (pode ficar stale).
        self._party_members_by_group: dict[int, set[str]] = {}
        # Throttle do aviso de ZEN baixo: login -> monotonic do último aviso. Evita spam no
        # Telegram (a conta reloga toda hora). Reseta no restart do agente (re-avisa 1×).
        self._low_zen_notified: dict[str, float] = {}
        self._configured_ini = config.get("backend.config_ini_path") or None
        self.client: ApiClient | None = None
        # Estado por login para o gatilho 2 (queda offline sem morte) e para o
        # controle de contas problematicas desta execucao.
        self._live_state: dict[str, dict[str, Any]] = {}
        # Sessao revogada/expirada no meio da execucao (401 mesmo apos refresh):
        # sem re-autenticar, o agente viraria "zumbi" — rodando, mas com toda
        # chamada falhando ate alguem reiniciar.
        self._auth_failed = False
        self._next_reauth_at = 0.0
        # Backoff de backend (rede/5xx/429) e estado de sessao perdida (zumbi).
        self._backend_fail_streak = 0
        self._backend_backoff_until = 0.0
        self._reauth_fail_streak = 0
        self._session_lost = False
        # Atraso adaptativo entre relogs sob saturacao (cresce com crash/hijack lento,
        # encolhe apos relogs limpos) — recua em vez de martelar e derrubar clientes.
        self._saturation_delay = 0.0
        self._clean_relogs = 0
        # Cache do conjunto "nao relogar" (config.json -> automation.no_relog_logins),
        # relido a quente por mtime para o toggle da GUI valer sem reiniciar o agente.
        self._no_relog_cache: set[str] = set()
        self._no_relog_mtime: float = -1.0

    # ── estado por conta / contas problematicas ─────────────────────────────────
    @staticmethod
    def _new_live_state() -> dict[str, Any]:
        return {
            "offline_count": 0,
            "last_death_at": None,
            "initialized": False,
            "relog_count": 0,             # relogs tentados nesta execucao
            "seen_online_after_relog": False,
            "online_since": None,         # inicio da janela online atual (time.time())
            "problematic": False,         # despriorizada; retentada quando a fila esvazia
            "next_problem_retry": 0.0,    # quando a proxima retentativa pode acontecer
            # Anti-deteccao: parking char que MORRE nao reloga na hora (padrao de bot).
            # Segura o relog ate este timestamp (time.time()); 0 = sem hold.
            "parking_death_hold_until": 0.0,
        }

    def _state_for(self, login: str) -> dict[str, Any]:
        return self._live_state.setdefault(
            str(login or "").strip().lower(), self._new_live_state()
        )

    def _is_problematic(self, login: str) -> bool:
        state = self._live_state.get(str(login or "").strip().lower())
        return bool(state and state.get("problematic"))

    def _mark_problematic(self, login: str, reason: str) -> None:
        state = self._state_for(login)
        state["offline_count"] = 0
        if not state["problematic"]:
            state["problematic"] = True
            # Primeira marcacao: elegivel assim que a fila normal esvaziar; as
            # retentativas seguintes respeitam PROBLEMATIC_RETRY_SECONDS.
            state["next_problem_retry"] = 0.0
            self.user_logger.warning(
                "Conta '%s' marcada como problematica (%s). Sera tentada novamente "
                "quando a fila esvaziar (depois a cada %d min).",
                login, reason, int(PROBLEMATIC_RETRY_SECONDS // 60),
            )

    def _unmark_problematic(self, login: str) -> None:
        state = self._state_for(login)
        if state["problematic"]:
            state["problematic"] = False
            state["next_problem_retry"] = 0.0
            self.user_logger.info(
                "Conta '%s' voltou a ficar estavel; desmarcada como problematica.", login
            )

    # ── anti-deteccao: hold de relog apos morte de parking char ──────────────────
    def _char_has_parking_coords(self, char_name: str) -> bool:
        """True se o personagem tem coordenada de parking cadastrada (move_targets),
        match case-insensitive pelo nome. Decide se a regra de hold pos-morte vale."""
        name = str(char_name or "").strip()
        if not name:
            return False
        targets_map = self.config.get("automation.move_targets", {}) or {}
        for key, value in targets_map.items():
            if str(key).strip().lower() == name.lower():
                return bool([c for c in (value or []) if isinstance(c, (list, tuple)) and len(c) >= 2])
        return False

    def _parking_death_delay(self) -> float:
        """Atraso (s) ~1h com jitter para o relog de um parking char que morreu —
        evita o padrão de bot 'morreu e voltou na hora ao mesmo spot'."""
        base = float(self.config.get("automation.parking_death_delay_seconds", 3600.0) or 3600.0)
        jit = float(self.config.get("automation.parking_death_delay_jitter_seconds", 900.0) or 0.0)
        if jit > 0:
            return max(60.0, base + random.uniform(-jit, jit))
        return base

    def _parking_hold_until(self, last_death_at: str | None, now: float) -> float:
        """Quando liberar o relog pós-morte de um parking char (epoch monotonic-like
        via time.time()): ~1h após a MORTE.

        Ancora na hora REAL da morte só quando o timestamp do backend tem fuso
        (`tzinfo` != None, sem ambiguidade): `death + delay`, com piso em `now`
        (se já passou 1h da morte, libera). Sem fuso (naive), evita erro de fuso e
        mede de `now` — o agente confirma a morte em segundos/poucos minutos, então
        fica ≈ 1h após a morte de qualquer forma."""
        delay = self._parking_death_delay()
        dt = self._parse_death_dt(last_death_at)
        if dt is not None and dt.tzinfo is not None:
            try:
                return max(now, dt.timestamp() + delay)
            except (OverflowError, OSError, ValueError):
                pass
        return now + delay

    def _parking_death_held(self, login: str) -> bool:
        """True se o login está num hold pós-morte (parking char) ainda vigente."""
        state = self._live_state.get(str(login or "").strip().lower())
        return bool(state) and float(state.get("parking_death_hold_until", 0.0) or 0.0) > time.time()

    def _relog_gap(self) -> float:
        return float(self.config.get("backend.relog_gap_seconds", RELOG_GAP_SECONDS) or 0)

    # ── resiliencia sob saturacao (Parte A) ──────────────────────────────────────
    def _note_relog_health(self, crashed: bool, capture_s: float) -> None:
        """Ajusta o atraso adaptativo entre relogs pela contencao observada: cresce
        quando o cliente crashou ou o hijack demorou muito a capturar a main thread;
        encolhe apos relogs limpos. Reduz a taxa de hijack quando a maquina sofre."""
        threshold = float(
            self.config.get("automation.saturation_capture_threshold", SATURATION_CAPTURE_THRESHOLD)
            or SATURATION_CAPTURE_THRESHOLD
        )
        cap = float(
            self.config.get("automation.saturation_delay_max", SATURATION_DELAY_MAX)
            or SATURATION_DELAY_MAX
        )
        step = max(self._relog_gap(), 10.0)
        if crashed or capture_s >= threshold:
            self._clean_relogs = 0
            self._saturation_delay = min(cap, self._saturation_delay + step)
            self.logger.warning(
                "Contencao (crash=%s, catch=%.1fs): atraso adaptativo entre relogs -> %.0fs.",
                crashed, capture_s, self._saturation_delay,
            )
        elif self._saturation_delay > 0:
            # Recupera rapido: como o limiar (10s) so dispara em crash real ou catch
            # extremo, basta UM relog limpo para encolher o backoff (antes exigia 3).
            self._clean_relogs += 1
            if self._clean_relogs >= 1:
                self._saturation_delay = max(0.0, self._saturation_delay - step)
                self._clean_relogs = 0
                self.logger.info(
                    "Sem contencao; reduzindo atraso adaptativo -> %.0fs.", self._saturation_delay
                )

    def _inter_relog_pause(self) -> None:
        """Respiro entre contas (gap base + atraso adaptativo de saturacao). Usa
        _stop.wait para o atraso longo nao engolir um pedido de parada."""
        delay = self._relog_gap() + self._saturation_delay
        if delay > 0:
            self._stop.wait(delay)

    def _too_many_clients(self) -> bool:
        """True se ha clientes MEGAMU demais rodando (maquina saturada) -> adia a
        passada inteira. Default desligado (limite 0). Contagem barata via tasklist."""
        limit = int(self.config.get("automation.max_clients_before_pause", 0) or 0)
        if limit <= 0:
            return False
        name = str(self.config.get("game.process_name") or "")
        if not name:
            exe = str(self.config.get("game.executable_path", "") or "")
            name = Path(exe).name if exe else "MEGAMU.exe"
        try:
            result = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH"],
                capture_output=True, text=True, timeout=10, check=False,
            )
        except Exception:
            return False
        low = name.lower()
        count = sum(1 for ln in (result.stdout or "").splitlines() if low in ln.lower())
        if count > limit:
            self.user_logger.info(
                "Maquina com %d cliente(s) MEGAMU (limite %d): adiando relogs para nao saturar.",
                count, limit,
            )
            return True
        return False

    def _check_rvas_present(self) -> None:
        """Sanidade barata dos RVAs IL2CPP no arranque: sem eles, o relog por memoria
        nao funciona. Avisa claramente (visivel na GUI) em vez de falhar com erros
        cripticos de 'memory read 0'. O caso de RVA presente mas STALE (aponta fora do
        modulo apos um update do jogo) e pego em uso, na guarda do main_thread_call."""
        if not bool(self.config.get("input.memory_ui.enabled", False)):
            return
        memory = self.config.get("memory", {}) or {}
        if not (memory.get("method_rvas") or {}) or not (memory.get("type_info_rvas") or {}):
            self.user_logger.warning(
                "RVAs IL2CPP ausentes/incompletos: o relog por memoria pode falhar. "
                "Verifique a conexao com o backend (runtime-config) ou atualize os RVAs."
            )

    # ── autenticacao ────────────────────────────────────────────────────────────
    def _build_client(self) -> ApiClient:
        # URL resolvida automaticamente (descoberta no GitHub) — o usuario nao digita.
        # Um valor em backend.api_url ainda funciona como override (dev).
        from . import discovery

        api_url = discovery.resolve_api_url(self.config.get("backend.api_url", "")).rstrip("/")

        def _persist(refresh_token: str, name: str) -> None:
            secure_store.save_session(api_url, name, refresh_token, slot=secure_store.SLOT_ORCHESTRATOR)

        # Slot proprio do orquestrador: nao compartilha token com a GUI (o refresh
        # rotativo de um revogaria o do outro). A URL salva e ignorada de proposito
        # porque dominio proprio e Railway sao o mesmo backend (token vale nos dois).
        session = secure_store.load_session(slot=secure_store.SLOT_ORCHESTRATOR)
        if session:
            name = session["name"]
            client = ApiClient(
                api_url, name=name, refresh_token=session["refresh_token"],
                on_token_update=lambda tok: _persist(tok, name),
            )
            try:
                if client.login():
                    self.logger.info("Sessao do agente restaurada (apelido: %s).", name)
                    return client
            except ApiError:
                pass
            # Token invalido/expirado: nao apaga (pode ser falha transitoria); cai
            # para o fallback de apelido+codigo do config, se houver.

        name = str(self.config.get("backend.name", "") or "").strip()
        code = str(self.config.get("backend.code", "") or "").strip()
        if not name or not code:
            raise ApiError("Sessao ausente: preencha backend.name e backend.code no config.json.")
        client = ApiClient(
            api_url, name=name, code=code,
            on_token_update=lambda tok: _persist(tok, name),
        )
        client.login()
        return client

    def _note_api_error(self, exc: ApiError) -> None:
        """Reage a uma falha de chamada ao backend.

        401 apos o retry de refresh = token morto (dispara reautenticacao). Demais
        erros (rede/5xx/429) acionam backoff para nao martelar o servidor nem formar
        thundering herd entre varios agentes; 429 honra o Retry-After do servidor.
        """
        if getattr(exc, "status", None) == 401:
            self._auth_failed = True
            return
        self._register_backend_failure(getattr(exc, "retry_after", None))

    def _register_backend_failure(self, retry_after: float | None = None) -> None:
        now = time.monotonic()
        if now < self._backend_backoff_until:
            # Ja recuando desta janela: nao reconta as falhas do mesmo ciclo, mas
            # estende se o servidor pediu um Retry-After maior.
            if retry_after:
                self._backend_backoff_until = max(
                    self._backend_backoff_until, now + float(retry_after)
                )
            return
        self._backend_fail_streak += 1
        base = min(LIVE_INTERVAL * (2 ** (self._backend_fail_streak - 1)), BACKEND_BACKOFF_MAX)
        delay = max(base, float(retry_after or 0.0)) + random.uniform(0.0, BACKEND_BACKOFF_JITTER)
        self._backend_backoff_until = now + delay
        self.logger.warning(
            "Backoff de backend: proxima passada em ~%.0fs (falhas seguidas=%d).",
            delay, self._backend_fail_streak,
        )

    def _note_api_success(self) -> None:
        """Backend respondeu: zera o backoff (sinal de recuperacao)."""
        if self._backend_fail_streak:
            self._backend_fail_streak = 0
            self._backend_backoff_until = 0.0

    def _emit_signal(self, marker: str) -> None:
        """Linha estruturada no stdout para a GUI ler do subprocesso (best-effort).

        Em terminal interativo (dev rodando `run_agent.py agent`) os marcadores so
        poluem — os logs legiveis ja cobrem o caso; so emitimos com stdout redirecionado
        (o caso da GUI, que le o stdout do subprocesso)."""
        try:
            if sys.stdout is not None and sys.stdout.isatty():
                return
            print(marker, flush=True)
        except Exception:
            pass

    # ── persistencia de quarentena/hold (sobrevive a restart do agente) ──────────
    _PERSIST_FIELDS = ("problematic", "next_problem_retry", "parking_death_hold_until")

    def _state_path(self) -> Path:
        from . import paths
        return paths.data_file(STATE_FILE)

    def _persist_state(self) -> None:
        """Salva so o essencial do _live_state (quarentena + hold pos-morte) para
        sobreviver a um restart — inclusive o auto-restart disparado pela GUI. Sem
        isso, um restart re-tentaria na hora contas problematicas/em hold."""
        try:
            snapshot = {
                login: {k: st.get(k) for k in self._PERSIST_FIELDS}
                for login, st in self._live_state.items()
                if st.get("problematic")
                or float(st.get("parking_death_hold_until", 0.0) or 0.0) > 0
            }
            path = self._state_path()
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(snapshot), encoding="utf-8")
            tmp.replace(path)
        except Exception as exc:
            self.logger.debug("Falha ao persistir estado de relog: %s", exc)

    def _load_persisted_state(self) -> None:
        try:
            path = self._state_path()
            if not path.exists():
                return
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            self.logger.debug("Falha ao carregar estado de relog: %s", exc)
            return
        if not isinstance(data, dict):
            return
        now = time.time()
        restored = 0
        for login, fields in data.items():
            if not isinstance(fields, dict):
                continue
            hold = float(fields.get("parking_death_hold_until", 0.0) or 0.0)
            problematic = bool(fields.get("problematic"))
            # So restaura o que ainda faz sentido (ainda problematica ou hold no futuro).
            if not problematic and hold <= now:
                continue
            state = self._state_for(login)
            state["problematic"] = problematic
            state["next_problem_retry"] = float(fields.get("next_problem_retry", 0.0) or 0.0)
            state["parking_death_hold_until"] = hold
            restored += 1
        if restored:
            self.logger.info(
                "Estado de relog restaurado: %d conta(s) em quarentena/hold.", restored
            )

    def _reauthenticate(self, now: float) -> None:
        """Reconstroi o cliente quando a sessao morreu no meio da execucao (ex.:
        refresh token revogado por logout na GUI ou rotacionado por outro processo).
        Com throttle para nao estourar o rate limit de login do backend.

        Apos SESSION_LOST_THRESHOLD falhas seguidas, declara a sessao perdida: avisa
        a GUI uma vez (__SESSION_LOST__) e passa a re-tentar devagar, em vez de virar
        um zumbi que roda com toda chamada falhando em silencio."""
        slow = self._reauth_fail_streak >= SESSION_LOST_THRESHOLD
        self._next_reauth_at = now + (SESSION_LOST_REAUTH_INTERVAL if slow else REAUTH_INTERVAL)
        try:
            self.client = self._build_client()
        except ApiError as exc:
            self._reauth_fail_streak += 1
            self.logger.error("Reautenticacao no backend falhou: %s", exc)
            if self._reauth_fail_streak == SESSION_LOST_THRESHOLD:
                self._session_lost = True
                self._emit_signal("__SESSION_LOST__")
                self.user_logger.warning(
                    "Sessao com o backend perdida (login revogado/expirado). Abra o "
                    "app e entre de novo; o agente segue tentando devagar."
                )
            return
        self._auth_failed = False
        if self._session_lost or self._reauth_fail_streak:
            self._emit_signal("__SESSION_OK__")
        self._reauth_fail_streak = 0
        self._session_lost = False
        self.user_logger.info("Sessao com o backend restabelecida.")

    def _no_relog_logins(self) -> set[str]:
        """Conjunto de logins que o usuario marcou como "nao relogar" na GUI.

        Relido do config.json em disco com cache por mtime, para o toggle valer SEM
        reiniciar o agente. A GUI e a unica escritora; em JSON parcial/erro de leitura
        (ex.: gravacao em curso) mantemos o ultimo conjunto bom.
        """
        try:
            mtime = Path(self.config.path).stat().st_mtime
        except OSError:
            return self._no_relog_cache
        if mtime != self._no_relog_mtime:
            try:
                with Path(self.config.path).open("r", encoding="utf-8") as handle:
                    data = json.load(handle)
                raw = ((data.get("automation") or {}).get("no_relog_logins")) or []
                self._no_relog_cache = {
                    str(x).strip().lower() for x in raw if str(x).strip()
                }
                self._no_relog_mtime = mtime
            except Exception:
                return self._no_relog_cache
        return self._no_relog_cache

    # ── ciclos periodicos ─────────────────────────────────────────────────────────
    def _sync_config(self, last_signature: str | None, force: bool) -> str | None:
        signature_info = megamu_config.config_signature(self._configured_ini)
        if signature_info is None:
            return last_signature
        signature, _ = signature_info
        if not force and signature == last_signature:
            return last_signature
        accounts = megamu_config.read_config(self._configured_ini)
        if not accounts:
            return signature
        try:
            result = self.client.push_config(accounts)
            self.user_logger.info(
                "config.ini sincronizado: %d criadas/atualizadas, %d ignoradas.",
                len(result.get("created", [])) + len(result.get("updated", [])),
                len(result.get("skipped", [])),
            )
            return signature
        except ApiError as exc:
            self._note_api_error(exc)
            self.logger.error("Falha ao enviar config.ini: %s", exc)
            return last_signature

    def _ping(self) -> None:
        try:
            self.client.ping(version=AGENT_VERSION)
            self._note_api_success()
        except ApiError as exc:
            self._note_api_error(exc)
            self.logger.debug("Ping falhou: %s", exc)

    # ── relog ──────────────────────────────────────────────────────────────────────
    def _party_mates_for(self, nome: str, santa_group: Any = None) -> list[str]:
        """Nicks do MESMO santa_group (menos o próprio) p/ DAR PT, ou [] se: PT desligada
        (party_enabled), char sem grupo, ou o grupo está em party_groups_off. Usa o mapa da
        última passada offline (self._santa_group_nicks). Se santa_group não vier (ex.: item de
        offattack sem o campo), descobre o grupo do char pelo NICK no mapa (reverse lookup)."""
        if not self.config.get("automation.party_enabled", False):
            return []
        me = str(nome or "").strip().lower()
        if not me:
            return []
        gnum: int | None = None
        if santa_group is not None:
            try:
                gnum = int(santa_group)
            except (TypeError, ValueError):
                gnum = None
        if gnum is None:  # reverse: acha o grupo que contém o nick
            for g, nicks in self._santa_group_nicks.items():
                if any(str(n).strip().lower() == me for n in nicks):
                    gnum = g
                    break
        if gnum is None:
            return []
        off = self.config.get("automation.party_groups_off", []) or []
        try:
            if gnum in {int(x) for x in off}:
                return []
        except (TypeError, ValueError):
            pass
        group = self._santa_group_nicks.get(gnum, [])
        if not group:
            return []
        # Quem está FORA da PT PEDE pra entrar (com a senha certa, entra — não depende de convite
        # do líder). Devolve os colegas (menos o próprio), ORDENADOS para o agente pedir na ordem
        # certa: 1) quem JÁ está na PT do grupo (mirar um membro -> ENTRA na PT existente, sem
        # formar paralela); 2) o ÂNCORA (1º nick, p/ convergir quando ninguém está em PT ainda);
        # 3) o resto. Sort estável -> mantém a ordem do dashboard dentro de cada nível. Sem líder.
        in_pt = {str(x).strip().lower() for x in self._party_members_by_group.get(gnum, set())}
        anchor = str(group[0]).strip().lower()
        others = [n for n in group if str(n).strip().lower() != me]
        others.sort(key=lambda n: (
            0 if str(n).strip().lower() in in_pt else 1,
            0 if str(n).strip().lower() == anchor else 1,
        ))
        return others

    def _group_of(self, nome: str) -> int | None:
        """Número do santa_group que contém o nick `nome` (reverse lookup no mapa da última
        passada offline). None se não achar."""
        me = str(nome or "").strip().lower()
        if not me:
            return None
        for g, nicks in self._santa_group_nicks.items():
            if any(str(n).strip().lower() == me for n in nicks):
                return g
        return None

    def _account_config(
        self,
        login: str,
        senha: str,
        character_nome: str,
        last_server: str | None,
        status: str | None = None,
        santa_group: Any = None,
    ) -> AppConfig:
        """Clona a config base e sobrepoe os campos especificos da conta."""
        data: dict[str, Any] = copy.deepcopy(self.config.data)
        data.setdefault("account", {})
        data["account"]["username"] = login
        data["account"]["password"] = senha
        data.setdefault("selection", {}).setdefault("character", {})
        data["selection"]["character"]["name"] = character_nome
        data["selection"]["character"]["index"] = 0
        # Status do personagem (do backend): usado para filtrar comandos de chat.
        data["selection"]["character"]["status"] = status
        # DAR PT: nicks do mesmo grupo santa (vazio se PT off / sem grupo / grupo desligado).
        data["selection"]["character"]["party_mates"] = self._party_mates_for(character_nome, santa_group)
        server = data["selection"].setdefault("server", {})
        server["name"], server["code"], server["index"] = None, None, None
        if last_server:
            if str(last_server).strip().isdigit():
                server["code"] = int(last_server)
            else:
                server["name"] = str(last_server)
        return AppConfig(path=self.config.path, data=data)

    def _cleanup_after_account(self, ok: bool) -> None:
        """Decide se fecha o cliente ao terminar uma conta.

        No sucesso, o /offattack devolve o launcher a tela de CONTAS (ACCOUNT_LIST),
        exatamente de onde o proximo login parte (botao "OUTRA CONTA"). Entao
        reaproveitamos o MESMO cliente (pula taskkill + relaunch + GameAssembly).
        Em falha/safezone, fechamos o launcher para a proxima conta comecar limpa.
        """
        reuse = bool(self.config.get("automation.reuse_client_between_accounts", True))
        if ok and reuse:
            return
        self._kill_game()

    def _kill_game(self) -> None:
        """Fecha SÓ o cliente que o agente abriu (por PID), nunca por nome.

        `taskkill /IM MEGAMU.exe` mataria TODOS os clientes — inclusive o que o
        usuário abriu para jogar. Por isso matamos apenas `self._game_pid`. Espera
        ativa o processo sumir (poll curto) para a troca entre contas ser rápida.
        """
        pid = self._game_pid
        if not pid:
            return
        try:
            subprocess.run(
                ["taskkill", "/F", "/PID", str(pid)],
                capture_output=True, timeout=20, check=False,
            )
        except Exception as exc:
            self.logger.debug("Falha ao encerrar pid %s: %s", pid, exc)
            return
        deadline = time.monotonic() + KILL_WAIT_SECONDS
        while time.monotonic() < deadline:
            if not self._pid_running(pid):
                self._game_pid = None
                return
            time.sleep(0.1)
        self.logger.debug("Pid %s ainda visivel apos %.1fs.", pid, KILL_WAIT_SECONDS)
        self._game_pid = None

    @staticmethod
    def _pid_running(pid: int) -> bool:
        """True se ainda existir um processo com esse PID (via tasklist)."""
        try:
            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True, text=True, timeout=10, check=False,
            )
        except Exception:
            return False
        return str(pid) in (result.stdout or "")

    def _do_relog(self, login: str, character_nome: str, server: Any, status: str | None = None,
                  santa_group: Any = None) -> tuple[bool, str]:
        """Executa o relog de uma conta (so o jogo, sem falar com o backend).

        Retorna (ok, reason). reason: ok | no_vip | already_logged |
        server_full_timeout | safezone | error | no_password | no_server.
        A re-tentativa de servidor cheio/conexao ja acontece DENTRO do run()
        (por tempo); aqui so re-abrimos o jogo em falha dura (crash/error).
        """
        login = str(login or "").strip()
        # Cinto-e-suspensorio: mesmo que algo escape dos filtros das filas, uma conta
        # marcada "nao relogar" nunca chega a abrir o jogo.
        if login.lower() in self._no_relog_logins():
            self.logger.info("Conta '%s' marcada para nao relogar -- pulando.", login)
            return False, "no_relog"
        senha = credentials.get_password(login)
        if not senha:
            self.logger.warning("Senha local nao encontrada para '%s' -- pulando.", login)
            return False, "no_password"
        if not server:
            self.logger.warning("Servidor desconhecido para '%s' -- pulando.", login)
            return False, "no_server"

        last_reason = "error"
        for attempt in range(1, MAX_RELOG_RETRIES + 1):
            if self._stop.is_set():
                return False, "stopped"
            self.logger.info(
                "Relog %s / %s (servidor %s) -- tentativa %d/%d",
                login, character_nome, server, attempt, MAX_RELOG_RETRIES,
            )
            cfg = self._account_config(login, senha, character_nome, server, status, santa_group)
            automation = LoginAutomation(config=cfg, logger=self.logger)
            # O agente é dono do seu cliente: reusa o pid que ele abriu e nunca anexa
            # ao cliente do usuário (dedicated). Atualiza o pid rastreado após o run.
            automation.owned_pid = self._game_pid
            automation.dedicated_client = bool(self.config.get("automation.dedicated_client", True))
            try:
                rc = automation.run()
            except Exception:
                self.logger.exception("Erro inesperado no relog de '%s'.", login)
                rc = 1
            if automation.game_pid:
                self._game_pid = automation.game_pid
            # Sinais de contencao -> atraso adaptativo entre relogs (Parte A).
            self._note_relog_health(
                crashed=bool(getattr(automation, "last_run_crashed", False)),
                capture_s=float(getattr(automation, "last_capture_seconds", 0.0) or 0.0),
            )
            # PARTY: agrega quem o char OBSERVOU na PT do seu grupo (p/ o próximo char do grupo
            # mirar um membro real e ENTRAR na PT existente). Só atualiza quando observou uma PT.
            members = getattr(automation, "last_party_members", None) or []
            if members:
                g = self._group_of(character_nome)
                if g is None and santa_group is not None:
                    try:
                        g = int(santa_group)
                    except (TypeError, ValueError):
                        g = None
                if g is not None:
                    self._party_members_by_group[g] = {str(m).strip() for m in members if str(m).strip()}
            # ZEN: avisa (Telegram via backend) se ficou abaixo do limiar. Não muda o relog.
            self._maybe_notify_low_zen(login, getattr(automation, "last_zen", None))
            reason = getattr(automation, "result_reason", "error")
            # Conta o desfecho de CADA tentativa (não só o final): 2 crashes seguidos
            # contam 2 — é o que mede a saúde/taxa de crash do hijack.
            outcome = "ok" if rc == 0 else reason
            self._relog_tally[outcome] = self._relog_tally.get(outcome, 0) + 1
            if rc == 0:
                return True, "ok"
            last_reason = reason
            # Sem VIP / ja logada / safezone: reabrir o jogo nao resolve -> sai logo.
            if reason in ("no_vip", "already_logged", "safezone"):
                return False, reason
            self._kill_game()
            if attempt < MAX_RELOG_RETRIES:
                # backoff simples; honra backend.relog_gap_seconds com piso no default
                time.sleep(max(self._relog_gap(), RELOG_GAP_SECONDS) * attempt)
        return False, last_reason

    def _relog_health_summary(self) -> str:
        """Resumo de uma linha dos desfechos de relog da sessão (ver _relog_tally).

        Crash/stall/stuck/ui_timeout = família do hijack sob carga (recuperável; o agente
        reabre + re-tenta). FALHA-LOGICA (error) é o que merece olhar. 'outros' = safezone,
        parking_failed, no_vip, etc. (desfechos esperados, não erros)."""
        t = self._relog_tally
        total = sum(t.values())
        ok = t.get("ok", 0)
        crash = t.get("crash", 0)
        stall = t.get("stall", 0)
        stuck = t.get("stuck", 0)
        uit = t.get("ui_timeout", 0)
        err = t.get("error", 0)
        outros = total - ok - crash - stall - stuck - uit - err
        return (
            f"Saude relogs (sessao): {total} tentativa(s) — {ok} OK, {crash} crash(recuperavel), "
            f"{stall} stall, {stuck} preso, {uit} ui-timeout, {err} FALHA-LOGICA, {outros} outros"
        )

    def _safe_confirm(self, account_id: int, success: bool, server: str | None, reason: str) -> None:
        try:
            self.client.confirm_relog(account_id, success, server, reason)
        except ApiError as exc:
            self._note_api_error(exc)
            self.logger.error("Falha ao confirmar relog de conta %d: %s", account_id, exc)

    def _report_event(self, account_id: int | None, login: str, reason: str) -> None:
        """Avisa o backend (Telegram) so nos casos que exigem acao do dono."""
        if reason == "no_vip":
            event = "no_vip"
        elif reason == "already_logged":
            event = "already_logged"
        else:
            return  # cheio/conexao/erro: sem Telegram, a conta volta pra fila
        try:
            self.client.report_account_event(account_id, login, event, detail=reason)
        except ApiError as exc:
            self._note_api_error(exc)
            self.logger.debug("Falha ao reportar evento da conta '%s': %s", login, exc)

    def _maybe_notify_low_zen(self, login: str, zen: int | None) -> None:
        """Avisa no Telegram (via backend, evento 'low_zen') quando o ZEN do personagem está
        abaixo de automation.low_zen_threshold. NÃO muda o relog. Throttle por conta
        (automation.low_zen_notify_cooldown_seconds) p/ não spammar — a conta reloga toda hora."""
        if zen is None or not login:
            return
        threshold = int(self.config.get("automation.low_zen_threshold", 100_000_000) or 0)
        if threshold <= 0 or zen >= threshold:
            return
        cooldown = float(self.config.get("automation.low_zen_notify_cooldown_seconds", 21600) or 0)
        key = login.lower()
        last = self._low_zen_notified.get(key)
        now = time.monotonic()
        if last is not None and (now - last) < cooldown:
            return  # já avisei recentemente — segura o spam
        try:
            resp = self.client.report_account_event(None, login, "low_zen", detail=f"{zen:,}")
            # Só conta como avisado (e segura o throttle) se o backend ACEITOU. Se ele recusar
            # (ex.: versão sem o evento 'low_zen' ainda, ou conta não encontrada), NÃO marca —
            # assim re-tenta no próximo relog quando o backend estiver atualizado.
            if isinstance(resp, dict) and resp.get("ok") is False:
                self.logger.warning(
                    "ZEN baixo em '%s' (%s) — backend NÃO avisou: %s",
                    login, f"{zen:,}", resp.get("detail") or resp,
                )
                return
            self._low_zen_notified[key] = now
            self.logger.info("ZEN baixo em '%s' (%s < %s) — avisei o backend (Telegram).",
                             login, f"{zen:,}", f"{threshold:,}")
        except ApiError as exc:
            self._note_api_error(exc)
            self.logger.debug("Falha ao reportar low_zen de '%s': %s", login, exc)
        except Exception:
            self.logger.debug("Falha ao reportar low_zen de '%s'", login)

    def _report_relog_started(self, account_id: Any, login: str, trigger: str) -> None:
        """Marca no backend que um relog desta conta começou (Account.relog_started_at):
        a queda do processo antigo não deve virar aviso "caiu (sem ser morte)"."""
        try:
            acc = int(account_id) if account_id else None
            self.client.report_account_event(acc, login, "relog_started", detail=trigger)
        except ApiError as exc:
            self._note_api_error(exc)
            self.logger.debug("Falha ao reportar relog_started da conta '%s': %s", login, exc)
        except Exception:
            self.logger.debug("Falha ao reportar relog_started da conta '%s'", login)

    # ── relog priorizado (offline + offattack numa unica passada) ───────────────────
    @staticmethod
    def _is_santa_status(value: Any) -> bool:
        return str(value or "").strip().lower() == "santa"

    @staticmethod
    def _relog_key(entry: dict) -> str:
        """Identidade da conta na fila. O login e a chave natural: account_id pode
        faltar no payload e virar 0, o que colidiria entre contas distintas."""
        login = str(entry.get("login") or "").strip().lower()
        return login or f"id:{int(entry.get('account_id') or 0)}"

    def _run_relogs(self) -> None:
        """Processa relogs SEMPRE pela maior prioridade, re-priorizando a cada conta:
          1) SANTA offline  2) SANTA offattack  3) offattack das demais  4) offline das demais

        Re-consulta as filas antes de cada relog: assim que uma conta SANTA e
        confirmada offline (a deteccao exige leituras seguidas), ela fura a fila na
        frente das de menor prioridade — em vez de o lote inicial inteiro rodar antes.
        `processed` evita reprocessar a mesma conta dentro do mesmo ciclo.
        """
        processed: set[str] = set()
        while not self._stop.is_set():
            picked = self._pick_next_relog(processed)
            if picked is None:
                break
            tier, kind, payload, key = picked
            processed.add(key)
            login = str(payload.get("login") or "")
            self.user_logger.info("Relog [%s]: %s", tier, login)
            if kind == "offline":
                self._process_offline_relog(payload)
            else:
                self._process_offattack_relog(payload)
        # Persiste quarentena/hold ao fim da passada (sobrevive a restart/auto-restart).
        self._persist_state()

    def _pick_next_relog(self, processed: set[str]) -> tuple[str, str, dict, str] | None:
        """Reconstroi as filas e devolve a conta de MAIOR prioridade ainda nao tratada
        neste ciclo, como (tier, kind, payload, key). None se nao ha mais nada."""
        offline_rows, problem_offline = self._collect_offline_to_relog()
        offattack_items, problem_offattack = self._collect_expired_offattacks()

        # Dedup: se a conta ja vai relogar por offline, ignora o offattack dela.
        offline_keys = {self._relog_key(r) for r in offline_rows}
        offattack_items = [
            it for it in offattack_items if self._relog_key(it) not in offline_keys
        ]
        problem_offline_keys = {self._relog_key(r) for r in problem_offline}
        problem_offattack = [
            it for it in problem_offattack if self._relog_key(it) not in problem_offline_keys
        ]

        key = self._relog_key
        santa = self._is_santa_status
        # Tier 1: SANTA offline
        for r in offline_rows:
            if key(r) not in processed and santa(r.get("status_geral")):
                return ("SANTA offline", "offline", r, key(r))
        # Tier 2: SANTA offattack
        for it in offattack_items:
            if key(it) not in processed and santa(it.get("character_status")):
                return ("SANTA offattack", "offattack", it, key(it))
        # Tier 3: offattack das demais
        for it in offattack_items:
            if key(it) not in processed and not santa(it.get("character_status")):
                return ("offattack", "offattack", it, key(it))
        # Tier 4: offline das demais
        for r in offline_rows:
            if key(r) not in processed and not santa(r.get("status_geral")):
                return ("offline", "offline", r, key(r))
        # Tier 5: contas problematicas — so quando a fila normal esvaziou.
        # Agenda ja a proxima janela de retentativa (cooldown) ao escolher.
        for entry, kind in (
            [(r, "offline") for r in problem_offline]
            + [(it, "offattack") for it in problem_offattack]
        ):
            if key(entry) not in processed:
                login = str(entry.get("login") or "")
                self._state_for(login)["next_problem_retry"] = (
                    time.time() + PROBLEMATIC_RETRY_SECONDS
                )
                self.user_logger.info("Retentando conta problematica: %s", login)
                return ("problematica", kind, entry, key(entry))
        return None

    def _collect_expired_offattacks(self) -> tuple[list[dict], list[dict]]:
        """Busca offattacks vencidos e devolve (normais, problematicas_elegiveis).

        Contas problematicas nao entram na fila normal; as que ja cumpriram o
        cooldown vao para a lista de retentativa (tier de menor prioridade)."""
        try:
            expired = self.client.get_expired_offattacks()
            self._note_api_success()
        except ApiError as exc:
            self._note_api_error(exc)
            self.logger.error("Falha ao buscar offattacks vencidos: %s", exc)
            return [], []
        if not expired:
            return [], []
        now = time.time()
        no_relog = self._no_relog_logins()
        normal: list[dict] = []
        problems: list[dict] = []
        for it in expired:
            login = str(it.get("login") or "")
            if login.strip().lower() in no_relog:
                continue
            if self._is_problematic(login):
                if now >= self._state_for(login)["next_problem_retry"]:
                    problems.append(it)
            else:
                normal.append(it)
        return normal, problems

    def _process_offattack_relog(self, item: dict) -> None:
        login = str(item.get("login") or "")
        account_id = int(item.get("account_id") or 0)
        server = item.get("last_server")
        # Anti-deteccao: parking char que morreu ha pouco nao reloga (nem por este
        # gatilho) ate o hold ~1h vencer. O hold e setado pelo poll de _detect_offline_relogs.
        if self._parking_death_held(login):
            self.user_logger.info(
                "'%s' morreu ha pouco — adiando relog por offattack (anti-deteccao).", login
            )
            return
        ok = False
        try:
            self._report_relog_started(account_id, login, "offattack")
            ok, reason = self._do_relog(
                login, str(item.get("character_nome") or ""), server,
                status=item.get("character_status"), santa_group=item.get("santa_group"),
            )
            self._safe_confirm(account_id, ok, str(server) if server else None, "ok" if ok else reason)
            if ok:
                self.user_logger.info("Relog OK: %s.", login)
                # Retentativa de problematica (ex.: safezone) que funcionou: desmarca.
                self._unmark_problematic(login)
            elif reason == "safezone":
                self._mark_problematic(login, "safezone: /offattack recusado")
            elif reason == "parking_failed":
                self._mark_problematic(login, "parking: nao chegou a coordenada configurada")
            else:
                self.user_logger.warning("Relog falhou: %s (%s).", login, reason)
                self._report_event(account_id, login, reason)
        except Exception:
            self.logger.exception("Erro ao processar relog de %s.", login)
        self._cleanup_after_account(ok)  # reaproveita o cliente no sucesso
        self._reset_live_state(login)
        self._inter_relog_pause()

    # ── gatilho 2: caiu offline sem ser por morte ───────────────────────────────────
    @staticmethod
    def _parse_death_dt(value: str | None):
        """Converte o texto de lastDeath em datetime (mesmos formatos do backend)."""
        s = str(value or "").strip()
        if not s:
            return None
        try:
            return datetime.fromisoformat(s)
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                continue
        return None

    @classmethod
    def _death_transition(cls, stored: str | None, current: str | None) -> tuple[bool, str | None]:
        """(morreu?, novo_baseline) — morte so quando lastDeath fica MAIS NOVO.

        Mudanca para um valor mais antigo nao e morte: acontece ao trocar de servidor
        (estatistica por servidor) ou de fonte. Espelha a logica do backend em
        DashboardService._track_status_transition. Compara os dois timestamps entre
        si (mesma origem), nunca com a hora local — imune a fuso.
        """
        cur = (str(current).strip() if current is not None else "") or None
        old = (str(stored).strip() if stored is not None else "") or None
        if cur is None or cur == old:
            return False, old
        if old is None:
            return False, cur  # primeira observacao = baseline silencioso
        cur_dt = cls._parse_death_dt(cur)
        old_dt = cls._parse_death_dt(old)
        if cur_dt is not None and old_dt is not None:
            if cur_dt > old_dt:
                return True, cur
            return False, old  # morte antiga de outro servidor: mantem o baseline novo
        return True, cur  # formato desconhecido: mudou => morte (comportamento antigo)

    def _reset_live_state(self, login: str) -> None:
        state = self._live_state.get(str(login or "").strip().lower())
        if state:
            state["offline_count"] = 0

    def _collect_offline_to_relog(self) -> tuple[list[dict], list[dict]]:
        """Detecta contas em uso que cairam offline sem ser por morte e devolve
        (prontas_para_relogar, problematicas_elegiveis_para_retentativa), atualizando
        self._live_state. Vazio se o relog offline estiver desligado ou houver erro
        de rede.

        O /dashboard/live ja so traz personagens em uso (status preenchido — "em uso",
        "farm - *", "santa"). Conta problematica (ex.: safezone — relogou, ficou online
        e caiu de novo em poucos minutos, repetidamente) e despriorizada: so e
        retentada quando a fila normal esvazia e respeitando o cooldown; ficar online
        estavel por RELOG_STABLE_SECONDS desmarca.
        """
        if not bool(self.config.get("backend.offline_relog_enabled", True)):
            return [], []
        try:
            live = self.client.get_live()
            self._note_api_success()
        except ApiError as exc:
            self._note_api_error(exc)
            self.logger.error("Falha ao buscar /dashboard/live: %s", exc)
            return [], []

        rows = live.get("rows", []) if isinstance(live, dict) else []
        needed_reads = int(self.config.get("backend.offline_reads_to_relog", DEFAULT_OFFLINE_READS) or DEFAULT_OFFLINE_READS)
        now = time.time()
        no_relog = self._no_relog_logins()
        to_relog: list[dict] = []
        problem_rows: list[dict] = []
        seen: set[str] = set()

        for row in rows:
            login = str(row.get("login") or "").strip()
            if not login:
                continue
            key = login.lower()
            seen.add(key)
            state = self._live_state.setdefault(key, self._new_live_state())
            # Conta marcada "nao relogar" na GUI: ignora o gatilho de queda offline
            # (mantem o estado, mas nunca entra na fila) ate o usuario desmarcar.
            if key in no_relog:
                state["offline_count"] = 0
                continue
            death = row.get("last_death_at")
            online = row.get("online")

            if state["initialized"]:
                death_changed, new_baseline = self._death_transition(state["last_death_at"], death)
                state["last_death_at"] = new_baseline
            else:
                death_changed = False
                state["last_death_at"] = (str(death).strip() if death is not None else "") or None
            state["initialized"] = True

            # Backend bloqueou esta conta (VIP expirado / reportado pelo agente):
            # nao relogar ate o dono reconfigurar no site.
            if bool(row.get("relog_blocked")):
                state["offline_count"] = 0
                continue

            # Backend confirmou (via transicoes persistidas): este offline foi por
            # MORTE -> nao relogar (promessa do aviso "morreu, nao vou relogar").
            # Diferente do death_changed local, sobrevive a restart do agente.
            if bool(row.get("offline_death")):
                state["offline_count"] = 0
                # Char que morreu NAO reloga na hora (padrao de bot / anti-deteccao):
                # segura ~1h (com jitter) ancorado na MORTE real e, passado o hold,
                # reloga. Mortos ha mais de ~1h voltam ja; recem-mortos esperam. Vale
                # para TODAS as contas (antes so as com coordenada de parking; sem isso
                # o char sem coordenada ficava "morto pra sempre" — uma vez morto nao
                # voltava online e o offline_death nunca se limpava). Parking, alem do
                # relog, volta ao spot pela coordenada no fluxo de login.
                hold_until = state["parking_death_hold_until"]
                if hold_until <= 0:
                    # Prefere o instante ABSOLUTO da morte (UTC, com fuso) vindo do
                    # backend -> ancora a 1h na morte real (preciso, imune a fuso,
                    # vale mesmo iniciando o agente depois). Fallback: last_death_at.
                    death_ts = row.get("offline_death_at") or death
                    hold_until = self._parking_hold_until(death_ts, now)
                    state["parking_death_hold_until"] = hold_until
                    self.user_logger.info(
                        "'%s' morreu — adiando relog ~%d min (anti-deteccao).",
                        login, int(max(0, hold_until - now) // 60),
                    )
                if now >= hold_until and state["relog_count"] < MAX_PROBLEMATIC_RELOGS:
                    to_relog.append(row)
                continue

            # Backend ainda esta confirmando se a queda foi morte (o lastDeath da
            # fonte atualiza com atraso): nao reloga nem conta leituras enquanto
            # pendente. Quando resolver, ou vem offline_death=True (nao reloga) ou
            # o flag some e a contagem normal segue.
            if bool(row.get("offline_death_pending")):
                continue

            if death_changed:
                # Caiu por MORTE -> nao e este gatilho; zera a contagem.
                state["offline_count"] = 0
                continue

            if online is True:
                state["offline_count"] = 0
                state["parking_death_hold_until"] = 0.0  # voltou online -> zera hold de morte
                if state["online_since"] is None:
                    state["online_since"] = now
                if state["relog_count"] > 0:
                    # Voltou online depois de um relog nosso -> bom sinal.
                    state["seen_online_after_relog"] = True
                    if now - state["online_since"] >= RELOG_STABLE_SECONDS:
                        # Online estavel: relog consolidado, nao foi bounce de
                        # safezone. Zera o estado pos-relog (e desmarca, se preciso).
                        state["relog_count"] = 0
                        state["seen_online_after_relog"] = False
                        self._unmark_problematic(login)
                continue

            if online is False:
                state["online_since"] = None
                if state["problematic"]:
                    # Despriorizada: so retentada via tier proprio, com cooldown.
                    if now >= state["next_problem_retry"]:
                        problem_rows.append(row)
                    continue
                state["offline_count"] += 1
                if state["offline_count"] >= needed_reads:
                    if state["relog_count"] >= MAX_PROBLEMATIC_RELOGS:
                        reason = (
                            "caiu de novo apos relogar (sem morte)"
                            if state["seen_online_after_relog"]
                            else f"segue offline apos {state['relog_count']} relog(s)"
                        )
                        self._mark_problematic(login, reason)
                    else:
                        to_relog.append(row)
            else:
                # online desconhecido (None): nao conta.
                state["offline_count"] = 0

        # Diagnostico: distribuicao de `online` no /dashboard/live nesta passada.
        # Confirma se contas "em uso" que cairam chegam como online=False (relogaveis)
        # ou como None ("desconhecido", que o agente NAO reloga -> ficam presas).
        online_n = sum(1 for r in rows if r.get("online") is True)
        offline_n = sum(1 for r in rows if r.get("online") is False)
        unknown_n = sum(1 for r in rows if r.get("online") is None)
        # Por que uma conta offline NAO entra na fila: morte confirmada (offline_death),
        # janela de confirmacao (offline_death_pending), VIP/bloqueio (relog_blocked).
        death_n = sum(1 for r in rows if r.get("online") is False and r.get("offline_death"))
        pending_n = sum(1 for r in rows if r.get("online") is False and r.get("offline_death_pending"))
        blocked_n = sum(1 for r in rows if r.get("online") is False and r.get("relog_blocked"))
        self.logger.info(
            "Passada offline: %d linha(s) — online=%d offline=%d desconhecido(None)=%d "
            "[morte=%d pending=%d vip/bloq=%d]; %d na fila, %d problematica(s).",
            len(rows), online_n, offline_n, unknown_n,
            death_n, pending_n, blocked_n, len(to_relog), len(problem_rows),
        )
        # Mapa santa_group -> nicks (p/ dar PT ao grupo no relog). Reconstruído a cada passada
        # (a lista do /dashboard/live é completa). Só contas COM santa_group entram.
        groups: dict[int, list[str]] = {}
        for r in rows:
            sg = r.get("santa_group")
            nm = str(r.get("nome") or "").strip()
            if sg is None or not nm:
                continue
            try:
                groups.setdefault(int(sg), []).append(nm)
            except (TypeError, ValueError):
                continue
        self._santa_group_nicks = groups
        # Saúde dos relogs da SESSÃO (acumulado): crash recuperável vs falha de lógica real
        # — de relance dá pra ver se o agente está saudável ou se há um bug novo.
        if self._relog_tally:
            self.logger.info(self._relog_health_summary())
        # Nomes das contas offline suprimidas por morte (DEBUG) — confirma se sao as
        # "mortas ha muito tempo" e se tem coordenada de parking (que reloga apos hold).
        if death_n:
            mortos = [
                f"{r.get('login')}({'parking' if self._char_has_parking_coords(r.get('nome')) else 'sem-coord'})"
                for r in rows if r.get("online") is False and r.get("offline_death")
            ]
            self.logger.debug("Offline por morte (nao reloga): %s", ", ".join(mortos))

        # Limpa estado de logins que sumiram do dashboard. As problematicas ficam:
        # sumir momentaneamente da lista nao pode "desmarcar" a conta (ela so
        # desmarca por estabilidade online ou retentativa bem-sucedida).
        for key in list(self._live_state.keys()):
            if key not in seen and not self._live_state[key].get("problematic"):
                self._live_state.pop(key, None)

        return to_relog, problem_rows

    def _process_offline_relog(self, row: dict) -> None:
        login = str(row.get("login") or "")
        account_id = row.get("account_id")
        state = self._state_for(login)
        state["relog_count"] += 1
        state["offline_count"] = 0
        state["seen_online_after_relog"] = False
        state["online_since"] = None
        ok = False
        try:
            self._report_relog_started(account_id, login, "offline")
            ok, reason = self._do_relog(
                login, str(row.get("nome") or ""), row.get("server"),
                status=row.get("status_geral"), santa_group=row.get("santa_group"),
            )
            if ok:
                self.user_logger.info("Relog OK: %s.", login)
            elif reason == "safezone":
                self._mark_problematic(login, "safezone: /offattack recusado")
            elif reason == "parking_failed":
                self._mark_problematic(login, "parking: nao chegou a coordenada configurada")
            elif reason in ("no_vip", "already_logged"):
                self.user_logger.warning("Relog falhou: %s (%s).", login, reason)
                self._report_event(account_id, login, reason)
                self._mark_problematic(login, reason)
            else:
                self.user_logger.warning("Relog falhou: %s (%s).", login, reason)
        except Exception:
            self.logger.exception("Erro no relog offline de '%s'.", login)
        self._cleanup_after_account(ok)  # reaproveita o cliente no sucesso
        self._inter_relog_pause()

    # ── loop principal ─────────────────────────────────────────────────────────────
    def stop(self) -> None:
        self._stop.set()

    def _heartbeat_loop(self) -> None:
        """Thread daemon que emite __HEARTBEAT__ periodicamente. Roda em paralelo ao
        loop principal: continua batendo enquanto um relog longo bloqueia a thread
        principal, mas para se o processo travar de verdade — e e isso que a GUI usa
        para distinguir "relog em andamento" de "subprocesso congelado"."""
        while not self._stop.is_set():
            self._emit_signal("__HEARTBEAT__")
            self._stop.wait(HEARTBEAT_INTERVAL)

    def _maybe_swap_backend_url(self) -> None:
        """Re-resolve a URL do backend; se mudou (ex.: dominio proprio voltou apos um
        failover para o Railway), reconstroi o cliente para voltar ao primario."""
        from . import discovery
        try:
            url = discovery.resolve_api_url(self.config.get("backend.api_url", "")).rstrip("/")
        except Exception as exc:
            self.logger.debug("Re-resolucao da URL do backend falhou: %s", exc)
            return
        if self.client and url and url != self.client.base_url:
            self.logger.info(
                "URL do backend mudou (%s -> %s); reconstruindo cliente.",
                self.client.base_url, url,
            )
            try:
                self.client = self._build_client()
            except ApiError as exc:
                self.logger.error("Falha ao reconstruir cliente apos troca de URL: %s", exc)

    def run(self) -> int:
        try:
            self.client = self._build_client()
        except ApiError as exc:
            self.logger.error("Nao foi possivel autenticar no backend: %s", exc)
            return 1

        # RVAs IL2CPP servidos pelo backend sobrepoem o DEFAULT_CONFIG embutido no
        # .exe (sem reembarcar a cada update do jogo). Os configs clonados por conta
        # herdam de self.config.data. Best-effort: offline -> mantem os locais.
        from . import runtime_config
        if runtime_config.fetch_and_merge(self.config.data, self.client):
            self.logger.info("RVAs aplicados do backend (runtime-config) nesta execucao.")

        # Restaura quarentena/hold pos-morte de uma execucao anterior (sobrevive a
        # restart/auto-restart) antes de comecar a monitorar.
        self._load_persisted_state()
        # Sanidade dos RVAs (Parte D): avisa cedo e claro se faltarem.
        self._check_rvas_present()

        offline_enabled = bool(self.config.get("backend.offline_relog_enabled", True))
        self.user_logger.info("Agente iniciado. Monitorando contas para relog.")
        self.logger.info(
            "Agente iniciado (sync %ds, ping %ds, relog %ds, offline %s). Ctrl+C para sair.",
            int(SYNC_INTERVAL), int(PING_INTERVAL), int(LIVE_INTERVAL),
            "on" if offline_enabled else "off",
        )
        # Batimento em thread separada: sobrevive a um relog longo bloqueando a thread
        # principal, mas cessa se o processo travar (sinal de "congelado" para a GUI).
        threading.Thread(target=self._heartbeat_loop, daemon=True).start()

        last_sync = last_ping = last_relog = last_url_check = 0.0
        last_signature: str | None = None
        try:
            while not self._stop.is_set():
                now = time.monotonic()
                # Guarda de resiliencia: nenhum erro inesperado num tick pode matar
                # o monitoramento 24/7. Loga e segue (o proximo tick re-tenta).
                try:
                    if self._auth_failed and now >= self._next_reauth_at:
                        self._reauthenticate(now)
                    # Em backoff de backend (rede/5xx/429): adia sync e relog para nao
                    # martelar; o ping segue para detectar a recuperacao (e zerar o backoff).
                    backing_off = now < self._backend_backoff_until
                    if now - last_sync >= SYNC_INTERVAL and not backing_off:
                        last_signature = self._sync_config(last_signature, force=last_signature is None)
                        last_sync = now
                    if now - last_ping >= PING_INTERVAL:
                        self._ping()
                        last_ping = now
                    if now - last_url_check >= URL_RECHECK_INTERVAL:
                        self._maybe_swap_backend_url()
                        last_url_check = now
                    # Uma unica passada priorizada (SANTA offline -> SANTA offattack ->
                    # offattack demais -> offline demais). Offline e offattack juntos
                    # para a prioridade valer entre os dois gatilhos.
                    if now - last_relog >= LIVE_INTERVAL and not backing_off:
                        # Gate de carga: maquina saturada (clientes demais) -> adia a
                        # passada inteira em vez de tentar hijack e derrubar clientes.
                        if not self._too_many_clients():
                            self._run_relogs()
                        last_relog = now
                except Exception:
                    self.logger.exception("Erro inesperado no ciclo do agente; continuando.")
                self._stop.wait(LOOP_TICK)
        except KeyboardInterrupt:
            self.logger.info("Agente encerrado pelo usuario.")
        return 0
