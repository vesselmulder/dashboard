from __future__ import annotations

import enum
import logging
import random
import re
import time
from typing import Any, Callable

from .game_state_reader import CharacterInfo, GameStateReader, LobbyUiStatus, ServerInfo
from .humanize import Humanizer
from .input_controller import InputController
from .memory_reader import MainThreadStuck, MemoryReadError
from .offsets import BodyOffsets, LoginState, UserInventoryOffsets
from .process_launcher import ProcessLauncher
from .visual_fallback import VisualFallbackDetector
from .window_controller import WindowController


LOGIN_USABLE_STATES = {
    LoginState.LOGIN,
    LoginState.LOGIN_FORM,
    LoginState.ACCOUNT_LIST,
}


class LoginScreen(enum.Enum):
    """Tela de login classificada pela leitura de memória + próximo passo.

    O agente NUNCA assume uma transição fixa: a cada volta lê o estado real e age
    conforme esta classificação (ver _classify_login_screen)."""
    DONE = "done"            # login concluído (ServerList/jogo) — segue para o servidor
    FORM_READY = "form"      # formulário usuário/senha pronto — preencher
    ACCOUNT_LIST = "account"  # lista de contas salvas — abrir o form via "Outra Conta"
    WAIT = "wait"            # loading/oauth/leitura instável — esperar e reler


class NoVipError(RuntimeError):
    """Servidor-alvo (VIP) esta indisponivel -> conta provavelmente sem VIP."""


class AlreadyLoggedError(RuntimeError):
    """A conta ja esta logada em outro lugar (sessao real em outro dispositivo)."""


class ServerEntryTimeout(RuntimeError):
    """Nao conseguiu entrar no servidor dentro do orcamento (cheio/conexao)."""


class LoginBouncedError(RuntimeError):
    """Apos o submit do login, o jogo voltou para a tela de login/formulario
    (servidor rejeitou/instavel) em vez de mostrar a lista de servidores."""


class SafezoneError(RuntimeError):
    """O /offattack foi recusado (personagem em safezone): o cliente NAO voltou a
    tela de login. Nesse caso o orquestrador fecha o cliente e descarta a conta."""


class ParkingNotReachedError(RuntimeError):
    """Parking char NAO foi confirmado numa coordenada configurada (movimento falhou
    ou nao chegou). O /offattack e TODA a sequencia de chat sao abortados para nunca
    enviar /offattack fora do spot. O orquestrador re-tenta e, persistindo, marca a
    conta como problematica."""


class LoginAutomation:
    """Orquestrador do fluxo completo.

    Responsabilidade deste modulo:
    - abrir/encontrar o jogo;
    - esperar janela, GameAssembly.dll e MLoginUI.Instance;
    - usar memoria somente para estado/listas/validacao;
    - usar input real ou mensagens de janela para acionar a UI normal.
    """

    def __init__(self, config: Any, logger: logging.Logger) -> None:
        self.config = config
        self.logger = logger
        self.process_launcher = ProcessLauncher(config, logger)
        self.window_controller = WindowController(config, logger)
        self.state_reader: GameStateReader | None = None
        self.input: InputController | None = None
        self.visual: VisualFallbackDetector | None = None
        # Meia-extensao (design px) da bbox do botao "OUTRA CONTA" detectado
        # visualmente; o clique e sorteado dentro dela quando disponivel.
        self._another_account_visual_hitbox: list[float] | None = None
        # Motivo do resultado do ultimo run(): ok | no_vip | already_logged |
        # server_full_timeout | safezone | error. O orquestrador usa isto.
        # (already_logged tem o encanamento pronto, mas NENHUM caminho a lanca
        # ainda: falta um sinal confiavel do cliente para detectar "conta logada
        # em outro lugar" — hoje esse caso vira timeout/erro generico.)
        self.result_reason: str = "ok"
        # Multi-cliente: o orquestrador seta owned_pid (cliente que o agente abriu) e
        # dedicated_client (nunca anexar ao cliente do usuário). run() preenche
        # game_pid com o pid do processo Unity usado, para o orquestrador rastrear.
        self.owned_pid: int | None = None
        self.dedicated_client: bool = False
        # Sinais de contencao/saude do ultimo run() para o orquestrador recuar sob
        # carga (Parte A): maior "catch" do hijack (s) e se o cliente CRASHOU (morreu
        # durante o relog, nao um erro logico). Preenchidos ao fim de run().
        self.last_capture_seconds: float = 0.0
        self.last_run_crashed: bool = False
        self.game_pid: int | None = None
        # Estagio atual do fluxo (abrir cliente | login | servidor | personagem |
        # helper/chat). Setado ao longo de run() para que uma falha diga ONDE quebrou.
        self._stage: str = "init"
        # PARTY: membros da PT que o char OBSERVOU neste run() (read_party().members), ou []
        # se ficou fora. O orquestrador agrega isto p/ saber quais contas do grupo já estão na
        # PT (e mirar um membro real ao pedir). Ver _give_party_to_group.
        self.last_party_members: list[str] = []
        # ZEN: o "dinheiro" lido neste run() (read_zen), ou None se o inventário não
        # populou. O orquestrador avisa no Telegram quando fica abaixo do limiar.
        self.last_zen: int | None = None

    def run(self) -> int:
        """Executa o fluxo completo: login -> servidor -> personagem -> helper.

        Retorna 0 em sucesso e !=0 em falha; o motivo detalhado fica em
        self.result_reason (ok | no_vip | already_logged | server_full_timeout |
        safezone | error).
        """
        self.result_reason = "ok"
        self.last_run_crashed = False
        self._stage = "abrir cliente"
        # Log "limpo" (vai para a GUI): marcos do relog para o usuario ver o progresso
        # em vez de uma tela muda por 30-120s. Tambem servem de "sinal de vida" para a
        # deteccao de travamento da GUI (ver heartbeat do orquestrador).
        from .logger import get_user_logger
        user = get_user_logger()
        try:
            # 1. Encontra ou inicia o processo configurado. Se for launcher, a
            # proxima etapa troca para o processo que carregou GameAssembly.dll.
            user.info("  → abrindo o cliente do jogo…")
            launched = self.process_launcher.find_or_start(
                owned_pid=self.owned_pid, launch_new_if_missing=self.dedicated_client
            )
            self.window_controller.wait_for_main_window(launched.pid)
            game_process = self._wait_for_gameassembly(launched.pid)
            if game_process.pid != launched.pid:
                self.logger.info(
                    "Switching from launcher pid=%s to game pid=%s",
                    launched.pid,
                    game_process.pid,
                )
                self.window_controller.wait_for_main_window(game_process.pid)
            self.game_pid = game_process.pid
            if not self._memory_ui():
                # No modo por memória NÃO trazemos a janela pra frente: a UI é acionada
                # por memória (sem pixels/foco) e o usuário pode estar com outro jogo em
                # foco. Foreground só no caminho físico.
                self.window_controller.bring_to_front()
            # Redimensiona em ambos os modos: no memory_ui para uma resolução MENOR
            # (economia de CPU/GPU com muitos clientes); resize_client é SWP_NOACTIVATE,
            # então não rouba o foco mesmo com o jogo em segundo plano.
            self._resize_window_if_configured()
            self.input = InputController(self.config, self.logger, self.window_controller)
            self.visual = VisualFallbackDetector(self.config, self.logger, self.window_controller)

            # 2. A partir daqui a leitura de memoria esta disponivel. O context
            # manager fecha o handle do processo mesmo se alguma etapa falhar.
            with self._state_reader(game_process.pid) as state:
                if self._memory_ui():
                    # Mantém a main thread do Unity rodando quando o MEGAMU perde o
                    # foco (usuário em outro jogo) — senão runInBackground=false
                    # pausaria o loop e o acionamento por memória falharia.
                    state.ensure_run_in_background()
                    # Com muitos clientes o GPU satura e o cliente em 2º plano congela
                    # (present preso em ntdll) -> capar o FPS alivia e mantém o loop vivo.
                    state.ensure_frame_rate_cap()
                self._wait_initial_login_state(state)
                self._stage = "login"
                user.info("  → fazendo login…")
                self._perform_login(state)
                # Entrar no servidor com re-tentativa por tempo: servidor cheio ou
                # erro de conexao costumam manter/voltar a tela de servidor (raro:
                # tela de conta). Aqui detectamos a tela atual e continuamos dela.
                self._stage = "servidor"
                user.info("  → selecionando o servidor…")
                self._enter_game_with_retry(state)
                self._stage = "personagem"
                user.info("  → entrando no personagem…")
                self._select_character(state)
                self._stage = "helper/chat"
                user.info("  → iniciando o helper / enviando comandos…")
                self._start_helper(state)

            if self.config.get("automation.close_after_flow", False):
                self.logger.info("Closing game window because automation.close_after_flow=true")
                self.window_controller.close_window()

            self.logger.info("Flow completed")
            return 0
        except NoVipError as exc:
            self.result_reason = "no_vip"
            self.logger.warning("Sem VIP: %s", exc)
            return 2
        except AlreadyLoggedError as exc:
            self.result_reason = "already_logged"
            self.logger.warning("Conta ja logada em outro lugar: %s", exc)
            return 3
        except ServerEntryTimeout as exc:
            self.result_reason = "server_full_timeout"
            self.logger.warning("Nao consegui entrar no servidor: %s", exc)
            return 4
        except SafezoneError as exc:
            self.result_reason = "safezone"
            self.logger.warning("Safezone (offattack recusado): %s", exc)
            return 5
        except ParkingNotReachedError as exc:
            self.result_reason = "parking_failed"
            self.logger.warning("Parking nao confirmado; /offattack abortado: %s", exc)
            return 6
        except Exception as exc:
            # Diagnóstico: o jogo ainda está vivo? Se morreu, foi um CRASH do cliente
            # (não um erro lógico do agente) — orienta o backoff de saturação do
            # orquestrador (Parte A). Classifica a falha para um log claro e greppável.
            alive = self._pid_alive(self.game_pid) if self.game_pid else None
            categoria, causa = self._classify_failure(exc, alive)
            self.result_reason = categoria
            self.last_run_crashed = (categoria == "crash") or (alive is False)
            conta = str(self.config.get("selection.character.name", "") or "?")
            try:
                catch_s = float(getattr(self.state_reader.memory, "max_capture_seconds", 0.0) or 0.0) if (
                    self.state_reader is not None and self.state_reader.memory is not None) else 0.0
            except Exception:
                catch_s = 0.0
            if categoria == "error":
                # Erro de LÓGICA/desconhecido: o que de fato precisa de investigação ->
                # ERROR + traceback completo (passa a se destacar no log).
                self.logger.exception(
                    "Relog falhou [conta=%s estagio=%s]: erro de lógica/desconhecido — %s "
                    "(jogo vivo=%s, game_pid=%s)",
                    conta, self._stage, causa, alive, self.game_pid,
                )
            else:
                # CRASH/stall/preso/timeout: esperado sob carga multi-cliente; o agente
                # reabre o cliente e re-tenta. Uma linha WARNING autoexplicativa; o
                # traceback completo vai p/ DEBUG (mantido, sem poluir o log).
                self.logger.warning(
                    "Relog falhou [conta=%s estagio=%s]: %s — %s "
                    "(jogo vivo=%s, maior catch=%.1fs, game_pid=%s)",
                    conta, self._stage, categoria, causa, alive, catch_s, self.game_pid,
                )
                self.logger.debug("Traceback da falha [%s/%s]:", categoria, self._stage, exc_info=True)
            return 1
        finally:
            # Sinal de contenção (best-effort): maior "catch" do hijack nesta execução.
            try:
                if self.state_reader is not None and self.state_reader.memory is not None:
                    self.last_capture_seconds = float(
                        getattr(self.state_reader.memory, "max_capture_seconds", 0.0) or 0.0
                    )
            except Exception:
                pass

    @staticmethod
    def _classify_failure(exc: Exception, alive: bool | None) -> tuple[str, str]:
        """Classifica a exceção do run() em (categoria, causa_curta) para um log claro.

        Categorias: crash | stall | stuck | ui_timeout | error. As quatro primeiras são a
        família do hijack de memória sob carga multi-cliente (o cliente morre/trava no meio
        do main_thread_call e o agente reabre + re-tenta); 'error' é o que sobra = erro de
        LÓGICA do agente, que precisa de investigação (vai como ERROR + traceback)."""
        msg = str(exc)
        # 1ª linha da exceção (já traz o método do hijack, ex.: "main_thread_call[Button.Press
        # LoginFormEnterButton]: ...", e o histograma de módulos no stall) -> vira a "causa"
        # para o motivo aparecer na própria linha WARNING, sem depender do DEBUG.
        first = ((msg.splitlines() or [""])[0])[:240]
        if isinstance(exc, MainThreadStuck):
            return "stuck", first
        if isinstance(exc, MemoryReadError):
            if "MORREU" in msg or "MORRENDO" in msg or "crash sob carga" in msg:
                return "crash", first
            if "GameAssembly" in msg and "passou" in msg:
                return "stall", first
            if "ReadProcessMemory" in msg:
                return "crash", "leitura inválida no hijack (provável crash/ponteiro stale): " + first
            # Outras (RVA ausente, string inválida...): se o jogo morreu, crash; senão, lógica.
            return ("crash" if alive is False else "error"), "leitura de memória falhou: " + first
        if isinstance(exc, TimeoutError):
            if alive is False:
                return "crash", "UI sumiu porque o cliente morreu: " + first
            return "ui_timeout", "UI não apareceu no prazo (cliente lento/preso): " + first
        if alive is False:
            return "crash", f"{type(exc).__name__} com jogo morto: {first}"
        return "error", f"{type(exc).__name__}: {first}"

    def _enter_game_with_retry(self, state: GameStateReader) -> None:
        """Seleciona o servidor e entra, re-tentando por tempo se nao entrar.

        Le o LoginState a cada volta para saber em qual tela esta:
        - SERVER_LIST  -> seleciona o servidor (se nao entrar, re-tenta);
        - ACCOUNT_LIST/LOGIN/LOGIN_FORM -> bounce: refaz o login e volta;
        - LOADING/OAUTH -> espera.
        Sai quando os personagens aparecem (entrou) ou estoura o orcamento.
        """
        budget = float(self.config.get("automation.server_entry_budget_seconds", 15) or 15)
        retry_interval = float(
            self.config.get("automation.server_retry_interval_seconds", 1.0) or 1.0
        )
        retry_interval = max(0.2, retry_interval)  # piso: nunca girar em CPU
        deadline = time.monotonic() + budget
        attempt = 0
        # Diagnostico de "client travado": se a lista de servidores fica ilegivel
        # (ex.: Invalid List<T> size 3304, memoria corrompida em sessao longa) e
        # nunca conseguimos ler uma lista valida, fechar o jogo no fim para o
        # proximo relog abrir um client limpo.
        saw_list_error = False
        saw_valid_list = False
        consecutive_list_errors = 0
        stale_threshold = int(
            self.config.get("automation.stale_list_failures_to_restart", 5) or 5
        )
        # Watchdog de fase travada: marcador de progresso (estado + cronometro interno
        # do jogo). Se ficar parado, o client congelou/caiu -> reinicia em vez de
        # clicar as cegas. empty_list_count = SERVER_LIST com a UI sem servidores.
        stuck_timeout = float(self.config.get("automation.stuck_timeout_seconds", 8.0) or 8.0)
        if self._memory_ui():
            # A seleção por memória numa tela ociosa pode levar dezenas de segundos
            # (cada main_thread_call espera a main thread passar por GameAssembly);
            # não é "travado". Dá uma folga maior para o watchdog não matar à toa.
            stuck_timeout = max(stuck_timeout, float(
                self.config.get("automation.stuck_timeout_memory_ui_seconds", 60.0) or 60.0
            ))
        progress_marker: tuple | None = None
        progress_at = time.monotonic()
        empty_list_count = 0
        while True:
            # Checagem de prazo no TOPO: garante saida mesmo em caminhos que dao
            # `continue` (ex.: bounce ACCOUNT_LIST<->login) -> nunca loopa pra sempre.
            if time.monotonic() >= deadline:
                if saw_list_error and not saw_valid_list:
                    self._close_stale_client()
                raise ServerEntryTimeout(
                    f"nao entrei no servidor em {int(budget)}s (cheio/conexao)"
                )
            snapshot = None
            try:
                snapshot = state.read_login_state()
                current = snapshot.state
            except MemoryReadError:
                current = None

            # Watchdog: client congelado (mesmo estado + mesmo CurrentStateTime) ou
            # caido (leitura falha) por stuck_timeout -> reinicia o client.
            marker = (
                (snapshot.state.value, round(float(snapshot.state_time), 2))
                if snapshot is not None
                else None
            )
            now = time.monotonic()
            if marker != progress_marker:
                progress_marker = marker
                progress_at = now
            elif now - progress_at >= stuck_timeout:
                self.logger.warning(
                    "Client travado (sem progresso ha %.0fs, estado=%s); reiniciando.",
                    now - progress_at,
                    current.name if current else "?",
                )
                self._close_stale_client()
                raise ServerEntryTimeout("client travado (sem progresso)")

            if current == LoginState.SERVER_LIST:
                # Lista de servidores nao renderizada (a UI nao conhece servidores):
                # nao clicar as cegas. Apos N leituras assim, reinicia o client.
                if snapshot is not None and int(snapshot.active_server_count) <= 0:
                    empty_list_count += 1
                    self.logger.info(
                        "Lista de servidores ainda nao apareceu (active=0, %s/%s).",
                        empty_list_count, stale_threshold,
                    )
                    if empty_list_count >= stale_threshold:
                        self._close_stale_client()
                        raise ServerEntryTimeout("lista de servidores nao apareceu")
                    time.sleep(retry_interval)
                    continue
                empty_list_count = 0
                attempt += 1
                self.logger.info("Tentando entrar no servidor (tentativa %s).", attempt)
                try:
                    self._select_server(state)
                    return  # chegou aos personagens
                except NoVipError:
                    raise
                except MemoryReadError as exc:
                    # Lista ilegivel (memoria corrompida / client travado). Candidato
                    # a reinicio do client. MemoryReadError e subclasse de RuntimeError,
                    # entao precisa vir ANTES do except RuntimeError.
                    saw_list_error = True
                    consecutive_list_errors += 1
                    self.logger.info("Falha lendo a lista de servidores (%s); re-tentando.", exc)
                    # Estado ruim e deterministico: apos poucas falhas seguidas, fecha o
                    # jogo na hora (sem esperar o orcamento) para reabrir limpo.
                    if (
                        not saw_valid_list
                        and consecutive_list_errors >= stale_threshold
                    ):
                        self._close_stale_client()
                        raise ServerEntryTimeout(
                            "lista de servidores ilegivel apos "
                            f"{consecutive_list_errors} tentativas (client reiniciado)"
                        )
                except TimeoutError:
                    saw_valid_list = True
                    consecutive_list_errors = 0
                    conn = state.read_connection_state()
                    self.logger.info(
                        "Nao entrou (provavel servidor cheio/conexao). estado_conexao=%s", conn
                    )
                except RuntimeError as exc:
                    # leu a lista, mas o alvo ainda nao esta selecionavel; pode carregar depois
                    saw_valid_list = True
                    consecutive_list_errors = 0
                    self.logger.info("Selecao de servidor falhou (%s); re-tentando.", exc)
            elif current in (LoginState.ACCOUNT_LIST, LoginState.LOGIN, LoginState.LOGIN_FORM):
                self.logger.info("Voltou para a tela de conta/login; refazendo login.")
                try:
                    self._perform_login(state)
                    continue
                except TimeoutError:
                    pass
            elif current in (LoginState.LOADING, LoginState.OAUTH_LOADING, LoginState.OAUTH_LIST):
                time.sleep(1.0)
            else:
                time.sleep(0.5)

            time.sleep(retry_interval)

    def _close_stale_client(self) -> None:
        """Fecha a janela do jogo quando a lista de servidores fica ilegivel (client
        em estado ruim). O proximo relog abre um client limpo, que le a lista normal.
        Best-effort e respeita a config."""
        if not bool(self.config.get("automation.restart_client_on_stale_list", True)):
            return
        self.logger.warning(
            "Lista de servidores ilegivel (client em estado ruim); fechando o jogo "
            "para reabrir limpo no proximo relog."
        )
        try:
            self.window_controller.close_window()
        except Exception as exc:  # noqa: BLE001 - fechar e best-effort
            self.logger.info("Falha ao fechar o jogo: %s", exc)

    def inspect(self) -> int:
        """Modo diagnostico: nao automatiza cliques, apenas imprime o que leu."""
        try:
            launched = self.process_launcher.find_or_start()
            self.window_controller.wait_for_main_window(launched.pid)
            game_process = self._wait_for_gameassembly(launched.pid)
            if game_process.pid != launched.pid:
                self.logger.info(
                    "Switching from launcher pid=%s to game pid=%s",
                    launched.pid,
                    game_process.pid,
                )
                self.window_controller.wait_for_main_window(game_process.pid)
            # Tambem redimensiona no inspect: assim da para validar o resize pela
            # "Inspecionar" (o relog ja redimensiona no fluxo normal).
            self.window_controller.bring_to_front()
            self._resize_window_if_configured()
            with self._state_reader(game_process.pid) as state:
                self._wait_for_inspect_memory_ready(state)
                try:
                    snapshot = state.read_login_state()
                    self.logger.info(
                        "LoginUI=0x%X state=%s(%s) state_time=%.2f lock=%s active_servers=%s",
                        snapshot.login_ui,
                        snapshot.state.name,
                        snapshot.state.value,
                        snapshot.state_time,
                        snapshot.login_lock,
                        snapshot.active_server_count,
                    )
                except MemoryReadError as exc:
                    self.logger.warning("Could not read login state: %s", exc)

                try:
                    for server in state.read_servers():
                        self._log_server(server)
                except MemoryReadError as exc:
                    self.logger.warning("Could not read server list yet: %s", exc)

                try:
                    for character in state.read_characters():
                        self._log_character(character)
                except MemoryReadError as exc:
                    self.logger.warning("Could not read character list yet: %s", exc)

                try:
                    self._log_lobby_ui_status(state.read_lobby_ui_status())
                except MemoryReadError as exc:
                    self.logger.warning("Could not read LobbyUI status yet: %s", exc)

                try:
                    status = state.read_game_ui_status()
                    self.logger.info(
                        "GameUI core_ready=%s strict_ready=%s game_ui=0x%X chat=0x%X location=0x%X helper=0x%X chat_enabled=%s",
                        status.core_ready,
                        status.ready,
                        status.game_ui,
                        status.chat_frame,
                        status.location_frame,
                        status.helper_window,
                        status.chat_enabled,
                    )
                except MemoryReadError as exc:
                    self.logger.warning("Could not read GameUI status yet: %s", exc)
            return 0
        except Exception:
            self.logger.exception("Inspect failed")
            return 1

    def read_position(self) -> int:
        """CLI `getpos`: anexa ao cliente em execução e imprime a posição (x, y)."""
        try:
            launched = self.process_launcher.find_or_start()
            self.window_controller.wait_for_main_window(launched.pid)
            game_process = self._wait_for_gameassembly(launched.pid)
            with self._state_reader(game_process.pid) as state:
                self._wait_for_inspect_memory_ready(state)
                pos = state.read_player_position()
                candidates = state.read_position_candidates()
                world = state.read_current_map()
            from .config_manager import map_name
            # Mostra TODOS os candidatos de offset (ajuda a achar o certo se a posição
            # escolhida vier (0,0)/None) e o MAPA atual (WorldIndex).
            self.logger.info("Mapa atual: %s (%s)", world, map_name(world))
            print(f"mapa: {world} ({map_name(world)})")
            self.logger.info("Candidatos de posição: %s", candidates)
            print("candidatos:", candidates)
            if pos is None:
                self.logger.info("Posição indisponível (personagem não está no mundo?)")
                print("pos: indisponível (entre no mundo com um personagem primeiro)")
                return 1
            self.logger.info("Posição atual: x=%d y=%d", pos[0], pos[1])
            print(f"pos: x={pos[0]} y={pos[1]}")
            return 0
        except Exception:
            self.logger.exception("getpos falhou")
            return 1

    def read_zen(self) -> int:
        """CLI `getzen`: anexa ao cliente em execução e imprime os candidatos de ZEN do
        inventário (p/ calibrar qual offset é o 'dinheiro'). Só leitura."""
        try:
            launched = self.process_launcher.find_or_start()
            self.window_controller.wait_for_main_window(launched.pid)
            game_process = self._wait_for_gameassembly(launched.pid)
            with self._state_reader(game_process.pid) as state:
                self._wait_for_inspect_memory_ready(state)
                inv = state.read_inventory()
                candidates = state.read_zen_candidates()
                zen = state.read_zen()
            if not inv:
                self.logger.info("Inventário indisponível (entre no mundo com um personagem primeiro).")
                print("zen: indisponível (entre no mundo com um personagem primeiro)")
                return 1
            # Mostra TODOS os candidatos: o dono compara com o ZEN da tela e fixa
            # UserInventoryOffsets.ZEN no offset que bater.
            self.logger.info("Candidatos de ZEN (inv=0x%X): %s", inv, candidates)
            print(f"inventario: 0x{inv:X}")
            print("candidatos de zen:", candidates)
            print(f"zen (offset atual 0x{UserInventoryOffsets.ZEN:X}): {zen:,}" if zen is not None else "zen: None")
            return 0
        except Exception:
            self.logger.exception("getzen falhou")
            return 1

    def move_to(
        self,
        x: int,
        y: int,
        method: str = "Move.AutoMoveToCoord",
        distance: int = 1,
        timeout_s: float = 90.0,
        auto_type: int = 0,
        auto_helper: bool = False,
        follow_name: str | None = None,
    ) -> int:
        """CLI `moveto`: anexa ao cliente logado e anda até (x, y) por memória.

        SONDA de descoberta: além de tentar andar, loga o ESTADO INTERNO antes/depois
        (posição em todos os candidatos de offset, TargetCoordinates, AutoMoveWorking,
        IsFollowing) — assim dá para ver se a chamada teve efeito mesmo sem o char
        andar visivelmente. Com `--follow <nome>` testa o FOLLOW simulado (R&D): acha o
        Body pelo nome e seta FollowBody+IsFollowing por escrita, observando se anda.
        Exige memory.allow_write + allow_remote_calls (o __main__ liga na sessão)."""
        try:
            launched = self.process_launcher.find_or_start()
            self.window_controller.wait_for_main_window(launched.pid)
            game_process = self._wait_for_gameassembly(launched.pid)
            with self._state_reader(game_process.pid) as state:
                self._wait_for_inspect_memory_ready(state)
                before = state.read_move_state()
                self.logger.info("moveto ANTES: %s", before)
                print("ANTES:", before)
                if follow_name:
                    return self._probe_follow(state, follow_name, timeout_s)
                self.logger.info(
                    "moveto -> alvo=(%d, %d) via %s type=%s helper=%s",
                    x, y, method, auto_type, auto_helper,
                )
                state.move_player_to(
                    x, y, method=method, auto_type=auto_type, auto_helper=auto_helper,
                )
                arrived = state.wait_until_arrived(x, y, distance=distance, timeout_s=timeout_s)
                after = state.read_move_state()
            self.logger.info("moveto DEPOIS: %s (chegou=%s)", after, arrived)
            print("DEPOIS:", after, "| chegou =", arrived)
            return 0 if arrived else 2
        except Exception:
            self.logger.exception("moveto falhou")
            return 1

    def cmd_move(self, token: str, rva: int | None = None) -> int:
        """CLI `cmdmove`: testa a TROCA DE MAPA/variação por memória ("/move <token>").

        Por padrão move_to_map envia pelo chat (sem RVA dedicado). Com `--rva 0x...` injeta
        o RVA do handler direto (CommandManager.MoveCmd) só nesta sessão, p/ validar um
        candidato. Confirma por mudança de WorldIndex (cross-map) OU de POSIÇÃO (variação
        de mesmo WorldIndex, ex.: elbeland3). Exige memory.allow_write + allow_remote_calls
        (o __main__ liga). Pré: estar in-world."""
        from .config_manager import map_name
        try:
            if rva:
                # Override só em memória (nada gravado no config.json).
                self.config.data.setdefault("memory", {}).setdefault(
                    "method_rvas", {}
                )["CommandManager.MoveCmd"] = int(rva)
            launched = self.process_launcher.find_or_start()
            self.window_controller.wait_for_main_window(launched.pid)
            game_process = self._wait_for_gameassembly(launched.pid)
            with self._state_reader(game_process.pid) as state:
                self._wait_for_inspect_memory_ready(state)
                before = state.read_current_map()
                before_pos = state.read_player_position_strict()
                self.logger.info("cmdmove ANTES: mapa=%s (%s) pos=%s", before, map_name(before), before_pos)
                print(f"ANTES: mapa={before} ({map_name(before)}) pos={before_pos} — /move {token}")
                state.move_to_map(token)
                changed = False
                deadline = time.monotonic() + 20.0
                while time.monotonic() < deadline:
                    time.sleep(0.5)
                    cur = state.read_current_map()
                    cur_pos = state.read_player_position_strict()
                    map_changed = cur is not None and cur != before
                    pos_changed = bool(
                        before_pos and cur_pos
                        and (abs(cur_pos[0] - before_pos[0]) > 3 or abs(cur_pos[1] - before_pos[1]) > 3)
                    )
                    if map_changed or pos_changed:
                        changed = True
                        break
                after = state.read_current_map()
                after_pos = state.read_player_position_strict()
            self.logger.info("cmdmove DEPOIS: mapa=%s (%s) pos=%s mudou=%s", after, map_name(after), after_pos, changed)
            print(f"DEPOIS: mapa={after} ({map_name(after)}) pos={after_pos} | mudou = {changed}")
            if changed:
                print("OK: o /move funcionou (WorldIndex e/ou posição mudaram).")
            else:
                print("NÃO mudou — /move recusado, token inválido, ou (com --rva) RVA errado. Teste outro.")
            return 0 if changed else 2
        except Exception:
            self.logger.exception("cmdmove falhou")
            return 1

    def cmd_partytest(self, target_name: str | None, leave: bool = False) -> int:
        """CLI `partytest`: valida o DAR PT por pacote off-thread.

        Sem args: LISTA os bodies próximos (nome + Body.Index/servercode + coord) e lê a
        party atual — útil p/ achar o nick do vizinho. Com <nick>: chama request_party_by_nick
        (pacote {3A 05 8B SC_HI SC_LO} via GSConnection.BFPIIGGMIGN off-thread) e observa se a
        party FORMA (lê UserParty.Members antes/depois). Com --leave: testa sair da party.
        Exige memory.allow_write + allow_remote_calls (o __main__ liga). Pré: in-world, com o
        cliente do alvo por perto (online ou em offattack, mesma /re auto)."""
        try:
            launched = self.process_launcher.find_or_start()
            self.window_controller.wait_for_main_window(launched.pid)
            game_process = self._wait_for_gameassembly(launched.pid)
            with self._state_reader(game_process.pid) as state:
                self._wait_for_inspect_memory_ready(state)
                before = state.read_party()
                print(f"Player pos={state.read_player_position_strict()} | PARTY antes: {before}")
                self.logger.info("partytest: party_antes=%s", before)
                if leave:
                    ok = state.leave_party()
                    time.sleep(2.0)
                    print(f"leave_party -> {ok} | PARTY depois: {state.read_party()}")
                    return 0 if ok else 2
                if not target_name:
                    bodies = state.iter_world_bodies()
                    print(f"{len(bodies)} body(s) no mundo (servercode — nome — coord):")
                    for b in bodies:
                        nm = state.read_body_name(b)
                        if nm:
                            try:
                                sc = int(state.memory.read_int32(b + BodyOffsets.INDEX)) & 0xFFFF
                            except MemoryReadError:
                                sc = -1
                            print(f"  sc={sc:<6} {nm!r}  {state.read_body_coord(b)}")
                    print("\n(só listei. Para DAR PT: partytest <nick_do_vizinho>)")
                    return 0
                print(f"\nPedindo PT para {target_name!r}…")
                sent, nick = state.request_party_by_nick([target_name])
                if not sent:
                    print(f"{target_name!r} não está por perto — confira o nick na listagem (partytest sem args).")
                    return 2
                formed = False
                deadline = time.monotonic() + 12.0
                while time.monotonic() < deadline:
                    time.sleep(1.0)
                    cur = state.read_party()
                    if cur.get("in_party") or len(cur.get("members", [])) > len(before.get("members", [])):
                        formed = True
                        break
                after = state.read_party()
                self.logger.info("partytest DEPOIS: party=%s formou=%s", after, formed)
                print(f"PARTY depois: {after} | FORMOU = {formed}")
                if formed:
                    print("OK: o pacote de pedir PT funcionou (a party ganhou o membro).")
                else:
                    print("NÃO formou — opcode/formato do pacote, servercode (Body.Index), ou o alvo não "
                          "aceitou (offattack sem a mesma /re auto?). Ver o log (pkt enviado).")
                return 0 if formed else 2
        except Exception:
            self.logger.exception("partytest falhou")
            return 1

    def _probe_follow(self, state: GameStateReader, follow_name: str, timeout_s: float) -> int:
        """R&D: acha um Body pelo nome no mundo e segue por escrita (FollowBody+
        IsFollowing). Observa o estado a cada 1s para ver se o char anda atrás dele."""
        target = state.find_body_by_name(follow_name)
        if not target:
            print(f"follow: body '{follow_name}' não encontrado no mundo (veja o log).")
            return 2
        tname = state.read_body_name(target)
        self.logger.info("follow: alvo '%s' body=0x%X", tname, target)
        print(f"follow: seguindo '{tname}' (body=0x{target:X})")
        state.follow_body(target)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            time.sleep(1.0)
            self.logger.info("follow: estado=%s", state.read_move_state())
        after = state.read_move_state()
        print("DEPOIS:", after)
        return 0

    def _wait_for_inspect_memory_ready(self, state: GameStateReader) -> None:
        """Dá tempo para IL2CPP publicar TypeInfo/static fields no inspect.

        O modo inspect costuma ser iniciado com o jogo fechado. Nesse caso,
        GameAssembly.dll carrega antes de Mega.Game.Instance e MLoginUI.Instance
        estarem prontos. Essa espera curta evita falsos erros de leitura logo
        depois de abrir o processo.
        """
        timeout = self.config.timeout("inspect_ready_seconds")
        try:
            state.wait_for_game_instance(timeout=timeout)
        except TimeoutError as exc:
            self.logger.warning("Mega.Game.Instance was not ready for inspect: %s", exc)

        try:
            state.wait_for_mloginui(timeout=timeout)
        except TimeoutError as exc:
            self.logger.warning("MLoginUI.Instance was not ready for inspect: %s", exc)

    def _state_reader(self, pid: int) -> GameStateReader:
        self.state_reader = GameStateReader(self.config, self.logger, pid)
        return self.state_reader

    def _pid_alive(self, pid: int) -> bool | None:
        """Diagnóstico: o processo do jogo ainda existe? None se não der p/ checar."""
        try:
            return self.process_launcher.is_process_alive(pid, self.process_launcher.process_name())
        except Exception:  # noqa: BLE001 — diagnóstico best-effort
            return None

    def _wait_for_gameassembly(self, initial_pid: int):
        """Acha o processo Unity real esperando GameAssembly.dll carregar."""
        module_name = self.config.get("memory.gameassembly_module", "GameAssembly.dll")
        return self.process_launcher.wait_for_module_process(
            initial_pid=initial_pid,
            module_name=module_name,
            timeout=self.config.timeout("gameassembly_seconds"),
        )

    def _resize_window_if_configured(self) -> None:
        """Aplica o tamanho de janela configurado depois que a janela real existe.

        No modo por memória (memory_ui) usa uma resolução SEPARADA e menor (a UI é
        acionada por memória, sem pixels, então a janela pode ser pequena p/ economizar
        CPU/GPU com muitos clientes). SetWindowPos é SWP_NOACTIVATE -> não rouba o foco.
        No memory_ui o resize é ASSÍNCRONO (non_blocking): o cliente pode estar com a main
        thread parada (tela ociosa/2º plano) e o SetWindowPos síncrono travaria o agente
        sem timeout — foi o que fez o agente "parar sozinho"."""
        memory_ui = self._memory_ui()
        if memory_ui:
            if not self.config.get("game.memory_ui_resize_window", True):
                return
            width = int(self.config.get("game.memory_ui_window_width", 800) or 800)
            height = int(self.config.get("game.memory_ui_window_height", 600) or 600)
        else:
            if not self.config.get("game.resize_window", True):
                return
            width = int(self.config.get("game.window_width", 1280) or 1280)
            height = int(self.config.get("game.window_height", 720) or 720)
        try:
            self.window_controller.resize_client(width, height, non_blocking=memory_ui)
        except Exception as exc:
            self.logger.warning("Could not resize game window: %s", exc)

    def _wait_initial_login_state(self, state: GameStateReader) -> None:
        """Espera MLoginUI e uma tela de login utilizavel antes de digitar."""
        state.wait_for_mloginui(timeout=self.config.timeout("mloginui_seconds"))
        # Unity may apply saved fullscreen/resolution after the process appears. Resize
        # again once the login UI exists, closer to the moment we need input.
        self._resize_window_if_configured()

        snapshot = state.read_login_state()
        self.logger.info(
            "Login state after MLoginUI: %s (%s), state_time=%.2f",
            snapshot.state.name,
            snapshot.state.value,
            snapshot.state_time,
        )
        if snapshot.state in LOGIN_USABLE_STATES:
            self.logger.info("Login screen is already usable; skipping initial Loading wait")
            self._resize_window_if_configured()
            return

        try:
            state.wait_for_state(
                lambda snapshot: snapshot.state == LoginState.LOADING,
                timeout=self.config.timeout("loading_seen_seconds"),
                label="initial Loading state",
            )
        except TimeoutError:
            self.logger.warning("Loading state was not observed; continuing to wait for login UI")

        state.wait_for_state(
            lambda snapshot: snapshot.state in LOGIN_USABLE_STATES,
            timeout=self.config.timeout("login_screen_seconds"),
            label="usable login screen",
        )
        self._resize_window_if_configured()

    def _memory_ui(self) -> bool:
        """Modo sem monitor por memória: aciona a UI do login direto na memória
        (sem mouse/teclado/foreground). Ver docs/agente-monitores-desligados.md."""
        return bool(self.config.get("input.memory_ui.enabled", False))

    def _login_credentials(self) -> tuple[str, str]:
        username = str(self.config.get("account.username", "") or "")
        password = str(self.config.get("account.password", "") or "")
        if username and not password:
            # Senha nao fica em config.json: cai no store local (DPAPI), igual ao
            # fluxo agente. Permite "Testar Login" sem gravar senha em texto puro.
            from . import credentials

            password = str(credentials.get_password(username) or "")
        if not username or not password:
            raise ValueError(
                "Configure o login e cadastre a senha da conta (aba 'Cadastro de Contas')."
            )
        return username, password

    def _perform_login(self, state: GameStateReader) -> None:
        """Abre formulario, digita usuario/senha e espera ServerList."""
        username, password = self._login_credentials()

        if self._memory_ui():
            # memory_ui: fluxo DIRIGIDO POR TELA — lê o estado a cada passo e decide
            # (preencher / abrir via "Outra Conta" / esperar). Abre o form sozinho,
            # então não chama _open_login_form_if_needed aqui.
            self._perform_login_memory(state, username, password)
            return

        # Caminho físico (clique): garante o form e preenche pela UI.
        snapshot = state.read_login_state()
        self._open_login_form_if_needed(state, snapshot)
        input_controller = self._input()
        self.logger.info("Filling login form for account %r", username)
        # Usuario e senha seguem pelo fluxo normal da UI. Nao escrevemos esses
        # campos como ponteiros System.String em memoria gerenciada.
        input_controller.click_design(self.config.get("input.login_form.username"), "username")
        self._human().sleep(float(self.config.get("input.field_focus_delay_seconds", 0.25) or 0.25))
        input_controller.clear_field()
        input_controller.type_text(username)

        input_controller.click_design(self.config.get("input.login_form.password"), "password")
        self._human().sleep(float(self.config.get("input.field_focus_delay_seconds", 0.25) or 0.25))
        input_controller.clear_field()
        input_controller.type_text(password)

        self._ensure_remember_state(state, desired=bool(self.config.get("account.remember", False)))

        # Teto curto: servidor instavel pode devolver para a tela de login. Em vez de
        # esperar ~2min por LOADING/SERVER_LIST que nao vem, desiste rapido e deixa o
        # loop de re-tentativa (ou o backend) disparar de novo.
        confirm = float(self.config.get("automation.action_confirm_seconds", 15) or 15)
        self._submit_login_form(input_controller)
        state.wait_for_state(
            lambda item: item.state in (LoginState.LOADING, LoginState.SERVER_LIST),
            timeout=confirm,
            label="Loading after login submit",
        )
        try:
            self._wait_server_list_after_submit(state, confirm)
        except LoginBouncedError:
            # Servidor devolveu para o formulario (instavel/rejeitou). Re-submete
            # uma unica vez; no segundo bounce, falha com motivo claro.
            self.logger.warning(
                "Login devolvido para o formulario apos o submit; re-submetendo uma vez."
            )
            self._submit_login_form(input_controller)
            try:
                self._wait_server_list_after_submit(state, confirm)
            except LoginBouncedError:
                raise RuntimeError(
                    "Login devolvido para o formulario apos o submit (servidor "
                    "rejeitou/instavel); abortando sem esperar timeout."
                ) from None

    def _perform_login_memory(self, state: GameStateReader, username: str, password: str) -> None:
        """Login por memória DIRIGIDO POR TELA: leva até o formulário (abrindo via
        "Outra Conta" se for a lista de contas), preenche usuário/senha, desmarca
        "lembrar" e Entra — tudo via IL2CPP na main thread. Re-tenta uma vez em
        bounce. Cada (re)envio re-dirige a tela, então nunca assume transição."""
        self.logger.info("Login por memória para a conta %r", username)
        confirm = float(self.config.get("automation.action_confirm_seconds", 15) or 15)

        def submit_once() -> None:
            screen = self._drive_to_login_form_memory(state)
            if screen == LoginScreen.DONE:
                return  # já avançou (ServerList/jogo) — raro, mas válido
            state.login_via_memory(username, password)
            state.wait_for_state(
                lambda item: item.state in (LoginState.LOADING, LoginState.SERVER_LIST),
                timeout=confirm,
                label="Loading after memory login",
            )
            self._wait_server_list_after_submit(state, confirm)

        try:
            submit_once()
        except LoginBouncedError:
            self.logger.warning("Login (memória) devolvido ao formulário; reenviando uma vez.")
            try:
                submit_once()
            except LoginBouncedError:
                raise RuntimeError(
                    "Login devolvido para o formulário após o submit (memória); abortando."
                ) from None

    def _safe_account_count(self, state: GameStateReader) -> int | None:
        """Nº de contas salvas no cliente (None se a leitura falhar)."""
        try:
            return state.read_saved_account_count()
        except Exception as exc:  # noqa: BLE001
            self.logger.debug("Não consegui ler o nº de contas salvas: %s", exc)
            return None

    def _classify_login_screen(self, snapshot, account_count: int | None) -> LoginScreen:
        """Diz EM QUE TELA o login está e o próximo passo, só por leitura de memória
        (CurrentState + nº de contas salvas). Nunca assume transição.

        Caso-chave: no estado LOGIN(2), com 0 contas salvas o formulário aparece
        DIRETO (preencher); com contas salvas é a lista (abrir via "Outra Conta")."""
        if snapshot is None:
            return LoginScreen.WAIT
        st = snapshot.state
        if st == LoginState.SERVER_LIST:
            return LoginScreen.DONE
        if st == LoginState.LOGIN_FORM:
            return LoginScreen.FORM_READY
        if st == LoginState.ACCOUNT_LIST:
            return LoginScreen.ACCOUNT_LIST
        if st == LoginState.LOGIN:
            return LoginScreen.FORM_READY if account_count == 0 else LoginScreen.ACCOUNT_LIST
        # NONE / LOADING / OAUTH_LOADING / OAUTH_LIST (ou estado inesperado): esperar.
        return LoginScreen.WAIT

    def _drive_to_login_form_memory(self, state: GameStateReader) -> LoginScreen:
        """Dirige a tela de login até o formulário estar pronto (FORM_READY) ou o
        login já ter avançado (DONE), lendo o estado real a cada volta e agindo:
        abre via "Outra Conta" na lista de contas, espera nas telas de loading.
        Nunca assume transição. Espelha o padrão de _enter_game_with_retry
        (deadline + watchdog de fase travada). Levanta se não chegar no orçamento."""
        budget = float(self.config.get("automation.login_total_seconds", 90.0) or 90.0)
        confirm_timeout = self.config.timeout("login_form_confirm_seconds")
        poll = max(0.2, state.poll_interval)
        stuck_timeout = max(
            float(self.config.get("automation.stuck_timeout_seconds", 8.0) or 8.0),
            float(self.config.get("automation.stuck_timeout_memory_ui_seconds", 60.0) or 60.0),
        )
        account_count = self._safe_account_count(state)
        self.logger.info(
            "Login dirigido por tela: %s conta(s) salva(s) no cliente.",
            account_count if account_count is not None else "?",
        )
        deadline = time.monotonic() + budget
        last_marker: tuple | None = None
        progress_at = time.monotonic()
        pressed_another = False
        while True:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"não cheguei ao formulário de login em {int(budget)}s "
                    f"(última tela={last_marker})."
                )
            try:
                snap = state.read_login_state()
            except MemoryReadError:
                snap = None
            screen = self._classify_login_screen(snap, account_count)
            marker = (snap.state.value, round(float(snap.state_time), 2)) if snap else None
            if marker != last_marker:
                last_marker = marker
                progress_at = time.monotonic()
                if snap is not None:
                    self.logger.debug(
                        "Login tela=%s (estado=%s, %s contas, state_time=%.2f)",
                        screen.name, snap.state.name,
                        account_count if account_count is not None else "?", snap.state_time,
                    )

            if screen in (LoginScreen.FORM_READY, LoginScreen.DONE):
                return screen

            if screen == LoginScreen.ACCOUNT_LIST:
                # Já apertei "Outra Conta" e continuo em LOGIN -> o form abriu DENTRO
                # do estado LOGIN (cliente sem contas salvas, contagem incerta):
                # preenche direto em vez de re-apertar (re-apertar fecharia por toggle).
                if pressed_another and snap is not None and snap.state == LoginState.LOGIN:
                    self.logger.info(
                        "Form aberto no estado LOGIN após 'Outra Conta'; preenchendo direto."
                    )
                    return LoginScreen.FORM_READY
                self.logger.info("Tela de contas: acionando 'Outra Conta' por memória.")
                try:
                    state.press_account_list_another_button()
                    pressed_another = True
                except Exception as exc:  # noqa: BLE001
                    self.logger.warning("'Outra Conta' por memória falhou: %s", exc)
                # Espera o form abrir (vira LOGIN_FORM). Dá o tempo de confirmação cheio
                # quando há contas salvas (transição real esperada); curto quando a
                # contagem é incerta (pode ser 0 conta -> cai no fallback acima e preenche
                # direto em LOGIN). O loop relê e decide.
                self._await_login_form(
                    state, confirm_timeout if account_count else min(3.0, confirm_timeout)
                )
                continue

            # WAIT (loading/oauth/leitura instável): watchdog se travar de vez.
            if time.monotonic() - progress_at >= stuck_timeout:
                self.logger.warning(
                    "Tela de login travada (%s) por %.0fs; fechando o cliente para reabrir.",
                    last_marker, stuck_timeout,
                )
                self._close_stale_client()
                raise RuntimeError("tela de login travada; cliente fechado para reabrir.")
            time.sleep(poll)

    def _submit_login_form(self, input_controller) -> None:
        """Aciona o botao/Enter do formulario de login."""
        enter_point = self.config.get("input.login_form.enter")
        if enter_point:
            self.logger.info("Submitting login form")
            input_controller.click_design(enter_point, "login_enter")
        else:
            input_controller.press_enter()

    def _wait_server_list_after_submit(self, state: GameStateReader, timeout: float) -> None:
        """Espera ServerList apos o submit, detectando bounce de volta ao login.

        Hoje (logs de 10/06) o padrao de falha era: submit -> LOADING -> volta para
        LOGIN_FORM -> espera cega por ServerList ate TimeoutError mudo. Aqui, assim
        que o estado regressa para LOGIN_FORM/LOGIN depois de ter saido, levantamos
        LoginBouncedError na hora, com motivo claro.
        """
        deadline = time.monotonic() + timeout
        saw_progress = False
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                snapshot = state.read_login_state()
                if snapshot.state == LoginState.SERVER_LIST:
                    return
                if snapshot.state not in (LoginState.LOGIN, LoginState.LOGIN_FORM):
                    saw_progress = True
                elif saw_progress:
                    raise LoginBouncedError(
                        f"estado voltou para {snapshot.state.name} apos o submit"
                    )
            except LoginBouncedError:
                raise
            except Exception as exc:  # memoria pode oscilar durante o loading
                last_error = exc
                self.logger.debug("Waiting for ServerList after submit: %s", exc)
            time.sleep(state.poll_interval)
        raise TimeoutError(f"Timed out waiting for ServerList; last_error={last_error}")

    def _open_login_form_if_needed(self, state: GameStateReader, snapshot) -> None:
        """Garante que estamos no LoginForm antes de preencher credenciais."""
        if snapshot.state == LoginState.LOGIN_FORM:
            return

        # Em alguns momentos o jogo mostra contas salvas mas CurrentState ainda
        # aparece como LOGIN(2). Por isso existe a opcao click_another_account_first.
        click_from_login_state = bool(
            self.config.get("account.click_another_account_first", True)
        )
        should_click = snapshot.state == LoginState.ACCOUNT_LIST or (
            snapshot.state == LoginState.LOGIN and click_from_login_state
        )
        if not should_click:
            return

        try:
            refs = state.read_account_list_another_ui_refs()
            self.logger.info(
                "AccountListAnotherButton refs: button=0x%X targetGraphic=0x%X rectTransform=0x%X nativeRect=0x%X",
                refs["button"],
                refs["target_graphic"],
                refs["rect_transform"],
                refs["native_rect_transform"],
            )
        except Exception as exc:
            self.logger.warning("Could not read AccountListAnotherButton pointer: %s", exc)
        try:
            account_count = state.read_saved_account_count()
            self.logger.info("Saved account count=%s", account_count)
        except Exception as exc:
            account_count = None
            self.logger.warning("Could not read saved account count: %s", exc)

        self.logger.info(
            "Opening login form from state %s (%s)",
            snapshot.state.name,
            snapshot.state.value,
        )
        # NOTA: o memory_ui NÃO passa mais por aqui — usa o fluxo dirigido por tela
        # (_perform_login_memory -> _drive_to_login_form_memory), que trata o caso de
        # 0 contas salvas (form direto no estado LOGIN) pela classificação. Este método
        # serve o caminho FÍSICO (clique) e o opcional account.use_memory_button_press.
        # Janela de confirmação do LoginForm. A tela de login fica ociosa (sem foco/
        # animação) e tick devagar -> a transição LOGIN->LOGIN_FORM passa fácil dos 3s
        # antigos (sob carga de muitos clientes, o próprio Button.Press leva ~12s para
        # "pegar" a main thread). Com o teto baixo, o agente desistia ANTES de o form
        # abrir e nunca chegava a preencher. Agora o teto é configurável (default ~12s).
        confirm_timeout = self.config.timeout("login_form_confirm_seconds")
        # Aciona "Outra Conta" por memória (Button.Press na main thread). No memory_ui
        # tenta algumas vezes (a main thread pode estar ociosa) e NUNCA cai para clique
        # físico — sem monitor/foco o clique não funciona; se falhar, levanta erro
        # claro e o orquestrador reabre o cliente.
        if self._memory_ui() or self.config.get("account.use_memory_button_press", False):
            attempts = 3 if self._memory_ui() else 1
            for attempt in range(attempts):
                # Re-lê o estado ANTES de (re)apertar: numa tentativa anterior o form
                # pode ter aberto (transição lenta). Re-apertar "Outra Conta" com o form
                # já aberto pode fechá-lo/alternar — então só aperta se ainda estiver na
                # tela de login/contas.
                try:
                    current = state.read_login_state()
                except Exception:
                    current = snapshot
                if current.state == LoginState.LOGIN_FORM:
                    self.logger.info("LoginForm já aberto; seguindo para preencher.")
                    return
                if current.state not in (LoginState.LOGIN, LoginState.ACCOUNT_LIST):
                    # Saiu da tela de login (ex.: já em loading): não aperta, só espera.
                    if self._await_login_form(state, confirm_timeout):
                        return
                    continue
                self.logger.info(
                    "Abrindo LoginForm: tentativa %d/%d (estado=%s, state_time=%.2f)",
                    attempt + 1, attempts, current.state.name, current.state_time,
                )
                try:
                    if state.press_account_list_another_button() and self._await_login_form(
                        state, confirm_timeout
                    ):
                        return
                except Exception as exc:
                    self.logger.warning(
                        "Outra Conta por memória falhou (tentativa %d/%d): %s",
                        attempt + 1, attempts, exc,
                    )
            if self.config.get("account.use_memory_button_press", False) and not self._memory_ui():
                try:
                    self.logger.info("Button.Press não confirmou; tentando UnityEvent.Invoke")
                    state.invoke_account_list_another_onclick()
                    if self._await_login_form(state, confirm_timeout):
                        return
                except Exception as exc:
                    self.logger.warning("UnityEvent.Invoke não confirmou: %s", exc)
            if self._memory_ui():
                try:
                    final = state.read_login_state()
                    final_desc = f"{final.state.name}/{final.state.value}, state_time={final.state_time:.2f}"
                except Exception as exc:
                    final_desc = f"indisponível ({exc})"
                raise RuntimeError(
                    "Não consegui confirmar o LoginForm por memória (Outra Conta) após "
                    f"{attempts} tentativas (estado final={final_desc}); abortando "
                    "(sem clique físico no modo memória)."
                )

        if self._click_another_account_by_input(state, account_count):
            try:
                state.wait_for_state(
                    lambda item: item.state == LoginState.LOGIN_FORM,
                    timeout=self.config.timeout("login_form_seconds"),
                    label="LoginForm after input interaction",
                )
                return
            except TimeoutError:
                pass

        current = state.read_login_state()
        raise RuntimeError(
            "LoginForm state was not confirmed after opening attempts; "
            f"current state is {current.state.name} ({current.state.value}). "
            "Stopping before typing credentials into the wrong screen."
        )

    def _await_login_form(self, state: GameStateReader, timeout: float) -> bool:
        """Espera o estado virar LOGIN_FORM, com log do estado CRU a cada ~1s.

        Retorna True quando confirma; False no timeout (sem levantar). O log por poll
        é diagnóstico: se a tela continuar ociosa e o estado nunca chegar a 4, o log
        mostra o estado/state_time presos — distingue 'transição lenta' (timing) de
        'o estado nem muda' (comportamento do cliente)."""
        deadline = time.monotonic() + max(0.5, timeout)
        last_log = 0.0
        last_state = None
        while time.monotonic() < deadline:
            try:
                snap = state.read_login_state()
                if snap.state == LoginState.LOGIN_FORM:
                    return True
                now = time.monotonic()
                if snap.state != last_state or now - last_log >= 1.0:
                    self.logger.debug(
                        "Aguardando LoginForm: estado=%s (%s) state_time=%.2f",
                        snap.state.name, snap.state.value, snap.state_time,
                    )
                    last_log = now
                    last_state = snap.state
            except Exception as exc:
                self.logger.debug("Aguardando LoginForm: %s", exc)
            time.sleep(state.poll_interval)
        return False

    def _computed_another_account_point(self, account_count: int | None) -> list[int] | None:
        """Calcula o centro do botao 'Outra Conta' pelo numero de contas + grid.

        O botao fica sempre logo abaixo da ultima linha de contas. Com a contagem
        (lida da memoria) e a geometria do grid (config), da para mirar direto, sem
        cor. Retorna None quando nao da para calcular (contagem desconhecida) ou
        quando a lista estoura a area visivel (precisa rolar -> fluxo visual).
        """
        if account_count is None:
            return None
        cfg = self.config
        columns = max(1, int(cfg.get("input.login_form.account_list_columns", 2) or 2))
        visible_rows = max(1, int(cfg.get("input.login_form.account_list_visible_rows", 7) or 7))
        first_row_y = int(cfg.get("input.login_form.account_list_grid_first_row_y", 220) or 220)
        card_height = int(cfg.get("input.login_form.account_list_grid_card_height", 48) or 48)
        row_spacing = int(cfg.get("input.login_form.account_list_grid_row_spacing", 10) or 10)
        button_gap = int(cfg.get("input.login_form.account_list_button_gap", 18) or 18)
        button_height = int(cfg.get("input.login_form.account_list_button_height", 48) or 48)
        center_x = int(cfg.get("input.login_form.account_list_grid_center_x", 235) or 235)

        rows = (max(0, int(account_count)) + columns - 1) // columns
        if rows > visible_rows:
            # Lista maior que a area visivel: precisa rolar -> deixa o fluxo visual.
            return None
        grid_bottom = first_row_y + rows * card_height + max(0, rows - 1) * row_spacing
        center_y = grid_bottom + button_gap + button_height // 2
        return [center_x, center_y]

    def _click_another_account_by_input(
        self,
        state: GameStateReader,
        account_count: int | None,
    ) -> bool:
        """Rola o painel de contas e clica em 'Adicionar outra conta'."""
        another = self.config.get("input.login_form.another_account")
        if not another:
            self.logger.warning("No input.login_form.another_account coordinate configured")
            return False

        # 1) Caminho preferido: CALCULAR a posicao do botao a partir do numero de
        # contas (lido da memoria) + geometria do grid. Robusto e sem depender de
        # cor. So vale quando a lista cabe sem rolar; senao cai no fluxo abaixo.
        computed = self._computed_another_account_point(account_count)
        if computed is not None:
            self.logger.info(
                "Clicando no ponto calculado do botao 'Outra Conta' (contas=%s): %s",
                account_count, computed,
            )
            self._click_account_list_point(computed, "another_account_computed", force_physical=True)
            try:
                state.wait_for_state(
                    lambda item: item.state == LoginState.LOGIN_FORM,
                    timeout=self.config.timeout("login_form_seconds"),
                    label="LoginForm after computed point click",
                )
                return True
            except TimeoutError:
                self.logger.info("Ponto calculado nao confirmou LoginForm; tentando rolagem/visao.")

        anchor = self.config.get("input.login_form.account_list_scroll_anchor", [235, 470])
        use_visual = bool(
            self.config.get("input.login_form.another_account_use_visual_detection", True)
        ) and not bool(self.config.get("input.headless.enabled", False))
        # Rola em blocos e checa a deteccao visual a cada bloco, parando assim que
        # o botao aparece. Unity clampa no fim da lista, entao rolar demais e
        # inofensivo; isso funciona para qualquer numero de contas salvas.
        pulse = int(self.config.get("input.login_form.account_list_scroll_pulse_notches", -4) or -4)
        chunk = pulse * 3 if pulse else -12
        columns = max(1, int(self.config.get("input.login_form.account_list_columns", 2) or 2))
        # 40 e o chute para contagem DESCONHECIDA (None); 0 contas e um valor
        # valido e nao deve cair no chute (`or` trataria 0 como ausente).
        assumed_count = 40 if account_count is None else int(account_count)
        rows = (max(0, assumed_count) + columns) // columns
        max_chunks = max(8, rows + 12)
        pulse_delay = float(
            self.config.get("input.login_form.account_list_scroll_pulse_delay_seconds", 0.12) or 0
        )

        visual_point: list[int] | None = None
        if self.config.get("account.scroll_to_another_account", True):
            self.logger.info(
                "Rolando a lista de contas ate achar 'Outra Conta' (contas=%s, ate %s blocos)",
                account_count,
                max_chunks,
            )
            self._hover_account_list_point(anchor, "account_list_scroll_anchor")
            for _ in range(max_chunks):
                if use_visual:
                    visual_point = self._detect_another_account_button_point()
                    if visual_point:
                        self.logger.info("Botao 'Outra Conta' detectado em %s", visual_point)
                        break
                self._wheel_account_list_pulses(anchor, chunk, force_physical=False)
                if pulse_delay > 0:
                    self._human().sleep_floor(pulse_delay)
            else:
                self.logger.warning(
                    "Limite de rolagem atingido sem detectar o botao; tentando por coordenada."
                )

        settle = float(
            self.config.get("input.login_form.account_list_scroll_settle_seconds", 1.0) or 0
        )
        if settle > 0:
            self._human().sleep_floor(settle)

        attempts = int(self.config.get("input.login_form.account_list_click_attempts", 3) or 1)
        attempts = max(1, min(attempts, 8))
        use_messages = self._use_account_list_window_messages()
        allow_physical_fallback = bool(
            self.config.get("input.login_form.account_list_allow_physical_fallback", True)
        )
        for attempt in range(1, attempts + 1):
            force_physical = use_messages and allow_physical_fallback and attempt == attempts
            if use_visual:
                redetect = self._detect_another_account_button_point()
                if redetect:
                    visual_point = redetect
            click_points = [visual_point] if visual_point else self._another_account_click_points()
            self.logger.info(
                "Clicando 'Adicionar outra conta' (tentativa %s/%s, %s ponto(s))",
                attempt,
                attempts,
                len(click_points),
            )
            for index, point in enumerate(click_points, start=1):
                self._click_account_list_point(
                    point,
                    f"another_account[{index}]",
                    force_physical=force_physical,
                    # Ponto vindo da deteccao visual: sorteia dentro da bbox REAL
                    # do botao; senao usa a hitbox "another_account" da config.
                    hitbox=self._another_account_visual_hitbox if visual_point else None,
                )
                try:
                    state.wait_for_state(
                        lambda item: item.state == LoginState.LOGIN_FORM,
                        timeout=1.0,
                        label="LoginForm after add-account click attempt",
                    )
                    return True
                except TimeoutError:
                    pass
            # Empurrao extra caso o botao esteja so parcialmente visivel.
            self._wheel_account_list_pulses(
                anchor,
                int(self.config.get("input.login_form.account_list_retry_scroll_notches", -20) or -20),
                force_physical=force_physical,
            )
            time.sleep(0.3)
        return False

    def _another_account_click_points(self) -> list[list[int]]:
        """Retorna varios pontos provaveis do botao apos chegar ao fim da lista."""
        sweep = self.config.get("input.login_form.another_account_click_sweep", [])
        if isinstance(sweep, list) and sweep:
            result: list[list[int]] = []
            for point in sweep:
                if isinstance(point, list) and len(point) >= 2:
                    result.append([int(point[0]), int(point[1])])
            if result:
                return result
        point = self.config.get("input.login_form.another_account")
        return [[int(point[0]), int(point[1])]]

    def _detect_another_account_button_point(self) -> list[int] | None:
        """Usa screenshot para achar o centro real do botao depois do scroll.

        Tambem guarda a meia-extensao da bbox detectada (design px) para o clique
        ser sorteado dentro da area REAL do botao (imune a descalibracao).
        """
        if not self.config.get("input.login_form.another_account_use_visual_detection", True):
            return None
        if bool(self.config.get("input.headless.enabled", False)):
            # Sem monitor não há captura de tela confiável: usa direto o cálculo
            # por memória/coordenadas fixas (fallback existente).
            self.logger.debug("Modo sem monitor: pulando detecção visual do botão 'Outra Conta'.")
            return None
        try:
            match = self._visual().find_another_account_button()
            if not match:
                return None
            self._another_account_visual_hitbox = self._bbox_to_design_hitbox(match.bbox)
            return match.point
        except Exception as exc:
            self.logger.warning("Visual 'Outra Conta' detection failed: %s", exc)
            return None

    def _scroll_account_list_to_bottom(
        self,
        account_count: int | None,
        small_nudge: bool = False,
        force_physical: bool = False,
    ) -> None:
        """Le account_count e calcula quanto rolar o painel esquerdo de contas."""
        anchor = self.config.get("input.login_form.account_list_scroll_anchor", [405, 470])
        visible_rows = int(self.config.get("input.login_form.account_list_visible_rows", 7) or 7)
        columns = int(self.config.get("input.login_form.account_list_columns", 2) or 2)
        per_row = int(self.config.get("input.login_form.account_list_scroll_notches_per_row", -4) or -4)
        min_notches = int(self.config.get("input.login_form.account_list_min_scroll_notches", -10) or -10)
        max_notches = int(self.config.get("input.login_form.account_list_max_scroll_notches", -120) or -120)
        if small_nudge:
            notches = int(self.config.get("input.login_form.account_list_retry_scroll_notches", -20) or -20)
        elif account_count is None:
            notches = min_notches
        else:
            columns = max(1, columns)
            # Add one virtual item for the "Adicionar outra conta" button. If
            # the account count is odd, the last saved account can occupy the
            # centered row; the button is below it, so we intentionally scroll
            # extra rows instead of trusting the exact item grid.
            total_items = max(0, int(account_count)) + 1
            total_rows = (total_items + columns - 1) // columns
            extra_rows = int(self.config.get("input.login_form.account_list_scroll_extra_rows", 4) or 4)
            overflow_rows = max(1, total_rows - max(1, visible_rows) + max(0, extra_rows))
            notches = overflow_rows * per_row
            if per_row < 0:
                notches = max(max_notches, min(min_notches, notches))
            else:
                notches = min(max_notches, max(min_notches, notches))
            force_bottom = int(
                self.config.get("input.login_form.account_list_force_bottom_scroll_notches", -80)
                or 0
            )
            if force_bottom:
                if notches < 0 and force_bottom < 0:
                    notches = min(notches, force_bottom)
                elif notches > 0 and force_bottom > 0:
                    notches = max(notches, force_bottom)

        self.logger.info(
            "Scrolling account list to bottom at anchor=%s notches=%s account_count=%s force_physical=%s",
            anchor,
            notches,
            account_count,
            force_physical,
        )
        try:
            # No click here. Clicking or dragging inside the account grid can
            # select a saved account. We only hover/focus the scroll area and
            # send wheel pulses until the bottom clamps.
            self._hover_account_list_point(
                anchor,
                "account_list_scroll_anchor",
                force_physical=force_physical,
            )
            if notches:
                self._wheel_account_list_pulses(anchor, notches, force_physical=force_physical)
                settle_seconds = float(
                    self.config.get("input.login_form.account_list_scroll_settle_seconds", 1.0)
                    or 0
                )
                if settle_seconds > 0:
                    self.logger.info(
                        "Waiting %.2fs for account list scroll to settle before clicking",
                        settle_seconds,
                    )
                    self._human().sleep_floor(settle_seconds)
        except Exception as exc:
            self.logger.warning("Could not scroll account list: %s", exc)

    def _drag_account_list(
        self,
        account_count: int | None,
        small_nudge: bool,
        force_physical: bool = False,
    ) -> None:
        """Faz gestos de arrasto suficientes para revelar o final da lista."""
        if not self.config.get("input.login_form.account_list_use_drag", False):
            return
        start = self.config.get("input.login_form.account_list_drag_start", [235, 665])
        end = self.config.get("input.login_form.account_list_drag_end", [235, 285])
        drag_attempts = int(self.config.get("input.login_form.account_list_drag_attempts", 4) or 0)
        if small_nudge:
            drag_attempts = 1
        elif account_count is not None:
            visible_rows = int(self.config.get("input.login_form.account_list_visible_rows", 7) or 7)
            columns = int(self.config.get("input.login_form.account_list_columns", 2) or 2)
            total_rows = (max(0, int(account_count)) + max(1, columns) - 1) // max(1, columns)
            overflow_rows = max(1, total_rows - max(1, visible_rows) + 1)
            drag_attempts = max(drag_attempts, min(10, (overflow_rows + 3) // 4))
        drag_attempts = max(0, min(drag_attempts, 12))
        for index in range(drag_attempts):
            label = f"account_list_drag[{index + 1}]"
            if self._use_account_list_window_messages() and not force_physical:
                self._input().drag_design_message(start, end, label=label)
            else:
                self._input().drag_design(start, end, label=label)

    def _click_account_list_point(
        self,
        point: list[int],
        label: str,
        force_physical: bool = False,
        hitbox: list[float] | None = None,
    ) -> None:
        """Escolhe entre clique por mensagem e clique fisico para a lista."""
        if self._is_another_account_click(label) and self._use_physical_another_account_click():
            # Diferente do scroll: aqui o botao ja deve estar visivel. Unity
            # costuma aceitar melhor clique real do que WM_LBUTTON no Button.
            self._input().click_design(point, label, hitbox=hitbox)
        elif self._use_account_list_window_messages() and not force_physical:
            self._input().click_design_message(point, label)
        else:
            self._input().click_design(point, label, hitbox=hitbox)

    def _hover_account_list_point(
        self,
        point: list[int],
        label: str,
        force_physical: bool = False,
    ) -> None:
        """Foca a area de rolagem sem clicar em conta salva."""
        if self._account_list_requires_physical_hover() or force_physical:
            # Unity pode depender do cursor real estar sobre o ScrollRect para
            # aceitar wheel. Este movimento nao clica e nao seleciona conta.
            self._input().move_design(point, label)
        elif self._use_account_list_window_messages():
            self._input().move_design_message(point, label)
        else:
            self._input().move_design(point, label)

    def _wheel_account_list(
        self,
        point: list[int],
        notches: int,
        force_physical: bool = False,
    ) -> None:
        """Escolhe entre scroll por mensagem e scroll fisico para a lista."""
        if self._account_list_uses_physical_wheel() or force_physical:
            self._input().wheel_design(point, notches, "account_list")
        elif self._use_account_list_window_messages():
            self._input().wheel_design_message(point, notches, "account_list")
        else:
            self._input().wheel_design(point, notches, "account_list")

    def _wheel_account_list_pulses(
        self,
        point: list[int],
        total_notches: int,
        force_physical: bool = False,
    ) -> None:
        """Divide o scroll em pulsos para Unity nao ignorar um delta gigante."""
        if total_notches == 0:
            return
        pulse = int(self.config.get("input.login_form.account_list_scroll_pulse_notches", -4) or -4)
        if pulse == 0 or (total_notches < 0 < pulse) or (total_notches > 0 > pulse):
            pulse = -4 if total_notches < 0 else 4
        delay = float(
            self.config.get("input.login_form.account_list_scroll_pulse_delay_seconds", 0.12)
            or 0.12
        )
        remaining = int(total_notches)
        while remaining:
            if abs(remaining) <= abs(pulse):
                step = remaining
            else:
                step = pulse
            self.logger.info(
                "Account list scroll pulse: step=%s remaining_before=%s",
                step,
                remaining,
            )
            self._wheel_account_list(point, step, force_physical=force_physical)
            remaining -= step
            self._human().sleep_floor(max(0.03, delay))

    def _use_account_list_window_messages(self) -> bool:
        return bool(self.config.get("input.login_form.account_list_use_window_messages", True))

    def _account_list_requires_physical_hover(self) -> bool:
        return bool(
            self.config.get("input.login_form.account_list_require_physical_hover", True)
        )

    def _account_list_uses_physical_wheel(self) -> bool:
        return bool(self.config.get("input.login_form.account_list_use_physical_wheel", True))

    def _use_physical_another_account_click(self) -> bool:
        return bool(
            self.config.get("input.login_form.another_account_use_physical_click", True)
        )

    @staticmethod
    def _is_another_account_click(label: str) -> bool:
        return label.startswith("another_account")

    def _select_server(self, state: GameStateReader) -> None:
        """Escolhe servidor pela memoria e aciona a linha correspondente na UI.

        A memoria nos diz a lista completa e os flags de disponibilidade. A UI,
        porem, mostra uma lista filtrada: no log/screenshot, os servidores
        visiveis sao os que tem available_flag=True e wrapper_int>0. Por isso
        nao podemos clicar usando o indice bruto de ServerList.List. Primeiro
        convertemos para visible_rank, depois rolamos a lista se essa linha nao
        estiver na pagina atual.
        """
        servers = state.wait_for_servers(timeout=self.config.timeout("server_list_seconds"))
        for server in servers:
            self._log_server(server)
        selected = self._choose_server(servers)

        if self._memory_ui():
            self._select_server_memory(state, selected, servers)
            return

        force = bool(self.config.get("automation.force_enter_full_server", True))
        if not self._server_is_visible(selected):
            if not force:
                # Comportamento antigo: alvo desabilitado. Se for VIP (14-18), a conta
                # provavelmente esta sem VIP -> nao adianta re-tentar.
                if self._is_vip_server(selected):
                    raise NoVipError(
                        f"servidor VIP {selected.display_name!r} indisponivel (VIP expirado?)"
                    )
                raise RuntimeError(
                    f"servidor-alvo {selected.display_name!r} indisponivel no momento"
                )
            # Em evento o servidor enche o tempo todo e a entrada some, mas a vaga
            # abre logo. Em vez de desistir, clicamos no alvo mesmo assim e o loop de
            # re-tentativa (curto) insiste ate pegar uma vaga.
            self.logger.info(
                "Servidor-alvo %r aparece indisponivel/cheio; tentando entrar mesmo assim.",
                selected.display_name,
            )

        # Um servidor cheio continua ocupando uma linha na tela; para mirar certo,
        # contamos como "exibido" os visiveis + o alvo (mesmo cheio) no modo force.
        def _shown(server: ServerInfo) -> bool:
            return self._server_is_visible(server) or (
                force and server.index == selected.index
            )

        visible_rank = 0
        for server in servers:
            if server.index == selected.index:
                break
            if _shown(server):
                visible_rank += 1
        self.logger.info(
            "Selecting server index=%s visible_rank=%s name=%r code=%s",
            selected.index,
            visible_rank,
            selected.display_name,
            selected.likely_code,
        )

        visible_total = sum(1 for server in servers if _shown(server))
        first = self.config.get("input.server_list.first_item")
        row_height = int(self.config.get("input.server_list.row_height", 43))
        visible_rows = int(self.config.get("input.server_list.visible_rows", 10) or 10)
        self._capture_list_debug("server_list_before")
        anchor_kind, correction_rows, target_row = self._server_scroll_plan(
            visible_rank, visible_rows, visible_total
        )
        if anchor_kind == "bottom":
            # O scroll por linha e impreciso (o wheel do Unity nao move um numero
            # exato de linhas). Em vez de confiar na distancia, rolamos ate o fim
            # (o Unity clampa no ultimo item -> posicao deterministica) e miramos
            # contando a partir do fundo da pagina.
            self._scroll_server_list_to_bottom(visible_total)
        elif anchor_kind == "top":
            # Mesmo truque, ancorado no topo (clamp no primeiro item).
            self._scroll_server_list_to_top(visible_total)
        if correction_rows:
            # "Ponto cego": o alvo nao aparece nem na primeira pagina nem na
            # ultima (ha mais servidores do que duas paginas cobrem — ex.: 19
            # servidores com 8 linhas visiveis). Partindo da borda mais proxima,
            # corrige a diferenca com uma rolagem curta de poucas linhas, onde a
            # relacao notches-por-linha calibrada e confiavel.
            self.logger.info(
                "Servidor-alvo fora das paginas ancoradas; corrigindo %s linha(s) "
                "a partir do %s.",
                correction_rows,
                "fim" if anchor_kind == "bottom" else "topo",
            )
            self._scroll_server_list(correction_rows)
        point = [int(first[0]), int(first[1]) + target_row * row_height]
        self.logger.info(
            "Clicking server row=%s point=%s (visible_rank=%s visible_total=%s)",
            target_row,
            point,
            visible_rank,
            visible_total,
        )
        self._capture_list_debug("server_list_click")
        # Clique no PONTO EXATO da linha: jitter de posicao na lista empurrava o
        # clique para a linha vizinha (conectava no servidor errado).
        self._input().click_design(point, f"server[{selected.index}]")
        if self.config.get("input.server_list.confirm_with_enter", True) or bool(
            self.config.get("input.headless.enabled", False)
        ):
            self._input().press_enter()

        self._wait_characters_or_bounce(state)

    def _select_server_memory(
        self, state: GameStateReader, selected: ServerInfo, servers: list[ServerInfo]
    ) -> None:
        """Seleciona o servidor escolhido por memória (sem mouse/monitor).

        Calcula o rank visível do alvo (as linhas instanciadas = servidores visíveis,
        em ordem) para o press direto por índice; casa pelo Label como confirmação e
        cai na varredura se o índice não bater. Espera o lobby (ciente de bounce).
        """
        names = [
            selected.strings.get(k)
            for k in ("string_30", "string_20", "string_28")
            if selected.strings.get(k)
        ]
        wanted = {str(n).strip().lower() for n in names if n}
        # Rank visível = nº de servidores visíveis antes do alvo (a UI só instancia os
        # visíveis, na mesma ordem da lista de dados).
        visible_rank = sum(
            1 for s in servers
            if s.index < selected.index and self._server_is_visible(s)
        )
        self.logger.info(
            "Selecionando servidor por memória: index=%s rank_visivel=%s name=%r alvos=%s",
            selected.index, visible_rank, selected.display_name, sorted(wanted),
        )

        def matcher(label: str) -> bool:
            lab = (label or "").strip().lower()
            if not lab:
                return False
            return lab in wanted or any(n in lab for n in wanted)

        if not state.select_server_by_memory(matcher, target_index=visible_rank):
            raise RuntimeError(
                f"servidor-alvo {selected.display_name!r} não encontrado na lista (memória)"
            )
        self._wait_characters_or_bounce(state)

    def _wait_characters_or_bounce(self, state: GameStateReader) -> None:
        """Apos clicar no servidor, espera o lobby com teto curto e ciente de bounce.

        Servidor instavel costuma carregar e jogar de volta para a lista de servidores
        (ou login). Em vez de travar ~2min em wait_for_characters, abortamos assim que
        detectamos o retorno -> o loop de _enter_game_with_retry re-tenta na hora.
        """
        cap = float(self.config.get("automation.action_confirm_seconds", 15) or 15)
        deadline = time.monotonic() + cap
        left_server_list = False
        while time.monotonic() < deadline:
            try:
                characters = state.read_characters()
            except MemoryReadError:
                characters = None
            if characters:
                self.logger.info("Read %s character entries (entrou no lobby).", len(characters))
                return
            try:
                current = state.read_login_state().state
            except MemoryReadError:
                current = None
            if current in (LoginState.LOADING, LoginState.OAUTH_LOADING):
                left_server_list = True  # saiu da lista -> carregando
            elif current == LoginState.SERVER_LIST and left_server_list:
                raise TimeoutError(
                    "servidor instavel: voltou para a lista de servidores apos selecionar"
                )
            elif current in (LoginState.LOGIN, LoginState.LOGIN_FORM, LoginState.ACCOUNT_LIST):
                raise TimeoutError(f"voltou para {current.name} apos selecionar servidor")
            time.sleep(0.25)
        raise TimeoutError("lobby nao carregou no tempo (servidor instavel/cheio)")

    def _server_visible_rank(self, servers: list[ServerInfo], selected: ServerInfo) -> int:
        """Retorna a posicao do servidor dentro da lista que o jogador enxerga.

        ServerList.List contem tambem entradas escondidas/indisponiveis, como
        Sv8/Sv9/Speed quando a conta nao pode entrar. A tela compacta a lista e
        pula essas entradas. Este metodo conta apenas os servidores que a UI
        deve estar exibindo antes do servidor escolhido.
        """
        if not self._server_is_visible(selected):
            raise RuntimeError(
                "Selected server is not currently visible/selectable: "
                f"index={selected.index} name={selected.display_name!r} "
                f"available_flag={selected.available_flag} wrapper_int={selected.wrapper_int}"
            )

        rank = 0
        for server in servers:
            if server.index == selected.index:
                return rank
            if self._server_is_visible(server):
                rank += 1

        raise RuntimeError(
            f"Selected server index={selected.index} was not found while calculating visible rank"
        )

    @staticmethod
    def _server_is_visible(server: ServerInfo) -> bool:
        """Heuristica baseada no dump/log: servidor clicavel tem flag A e carga."""
        return bool(server.available_flag and server.wrapper_int > 0)

    def _is_vip_server(self, server: ServerInfo) -> bool:
        """True se o servidor consta na lista de VIP (default Sv14..Sv18)."""
        vip_names = self.config.get("automation.vip_server_names", []) or []
        wanted = {str(n).strip().lower() for n in vip_names if str(n).strip()}
        if not wanted:
            return False
        candidates = {str(server.display_name or "").strip().lower()}
        for value in (server.strings or {}).values():
            if value:
                candidates.add(str(value).strip().lower())
        return bool(wanted & candidates)

    @staticmethod
    def _server_scroll_plan(
        visible_rank: int, visible_rows: int, visible_total: int
    ) -> tuple[str, int, int]:
        """Decide como alcancar a linha do servidor-alvo na lista rolavel.

        So existem duas posicoes de scroll deterministicas (o Unity clampa nas
        bordas): o topo e o fim. Tudo e derivado de visible_total (lido da
        memoria a cada relog) e visible_rows (config), entao continua valendo
        quando servidores sao adicionados/removidos.

        Retorna (ancora, linhas_de_correcao, linha_do_clique):
        - ("none", 0, rank): alvo na primeira pagina, clica sem rolar;
        - ("bottom", n<=0, row): rola ate o fim e sobe |n| linhas;
        - ("top", n>=0, row): rola ate o topo e desce n linhas.
        """
        visible_rows = max(1, int(visible_rows))
        if visible_rank < visible_rows:
            return ("none", 0, visible_rank)
        # Rank exibido na linha 0 depois de rolar ate o fim.
        bottom_first = max(0, int(visible_total) - visible_rows)
        if visible_rank >= bottom_first:
            return ("bottom", 0, visible_rank - bottom_first)
        # Ponto cego: nem na primeira pagina nem na ultima. Ancora na borda
        # mais proxima para a correcao ser a menor possivel.
        rows_down_from_top = visible_rank - (visible_rows - 1)
        rows_up_from_bottom = bottom_first - visible_rank
        if rows_down_from_top <= rows_up_from_bottom:
            return ("top", rows_down_from_top, visible_rows - 1)
        return ("bottom", -rows_up_from_bottom, 0)

    def _scroll_server_list(self, rows_to_scroll: int) -> None:
        """Rola a lista de servidores um numero exato de linhas (curto).

        rows_to_scroll > 0 desce; < 0 sobe. Usado apenas para a correcao do
        "ponto cego", onde a distancia e de poucas linhas — a faixa em que a
        relacao notches-por-linha calibrada e confiavel.
        """
        if rows_to_scroll == 0:
            return
        anchor = self.config.get("input.server_list.scroll_anchor", [382, 430])
        per_row = int(self.config.get("input.server_list.scroll_notches_per_row", -3) or -3)
        total_notches = rows_to_scroll * per_row
        self.logger.info(
            "Scrolling server list rows=%s anchor=%s notches=%s",
            rows_to_scroll,
            anchor,
            total_notches,
        )
        self._input().move_design(anchor, "server_list_scroll_anchor")
        self._wheel_server_list_pulses(anchor, total_notches)
        settle = float(self.config.get("input.server_list.scroll_settle_seconds", 0.5) or 0)
        if settle > 0:
            self._human().sleep_floor(settle)

    def _scroll_server_list_to_bottom(self, visible_total: int) -> None:
        """Rola a lista de servidores ate o fim (Unity clampa no ultimo item).

        Manda muito mais notches do que o necessario; rolar demais e inofensivo
        porque o ScrollRect trava no fim. Assim a pagina final fica numa posicao
        deterministica, sem depender da imprecisao do wheel por linha.
        """
        anchor = self.config.get("input.server_list.scroll_anchor", [382, 430])
        visible_rows = int(self.config.get("input.server_list.visible_rows", 10) or 10)
        # Rola so o necessario para passar do fim (mais uma margem). Unity clampa,
        # entao a margem e barata; antes mandava ~150 notches a toa.
        overflow_rows = max(1, int(visible_total) - visible_rows + 1)
        notches = -(overflow_rows * 6 + 12)
        self.logger.info(
            "Scrolling server list to bottom: visible_total=%s notches=%s",
            visible_total,
            notches,
        )
        self._input().move_design(anchor, "server_list_scroll_anchor")
        self._wheel_server_list_pulses(anchor, notches)
        settle = float(self.config.get("input.server_list.scroll_settle_seconds", 0.5) or 0)
        if settle > 0:
            self._human().sleep_floor(settle)

    def _scroll_server_list_to_top(self, visible_total: int) -> None:
        """Rola a lista de servidores ate o topo (Unity clampa no primeiro item).

        Espelho de _scroll_server_list_to_bottom: manda notches a mais (subir
        demais e inofensivo, o ScrollRect trava no inicio) para ficar numa
        posicao deterministica.
        """
        anchor = self.config.get("input.server_list.scroll_anchor", [382, 430])
        visible_rows = int(self.config.get("input.server_list.visible_rows", 10) or 10)
        overflow_rows = max(1, int(visible_total) - visible_rows + 1)
        notches = overflow_rows * 6 + 12
        self.logger.info(
            "Scrolling server list to top: visible_total=%s notches=%s",
            visible_total,
            notches,
        )
        self._input().move_design(anchor, "server_list_scroll_anchor")
        self._wheel_server_list_pulses(anchor, notches)
        settle = float(self.config.get("input.server_list.scroll_settle_seconds", 0.5) or 0)
        if settle > 0:
            self._human().sleep_floor(settle)

    def _capture_list_debug(self, suffix: str) -> None:
        """Salva um print da janela para calibrar coordenadas (se debug ligado)."""
        if not self.config.get("input.login_form.save_visual_debug_screenshots", False):
            return
        try:
            from pathlib import Path

            image = self._visual()._capture_client()
            directory = Path(self.config.get("input.login_form.visual_debug_dir", "logs"))
            directory.mkdir(parents=True, exist_ok=True)
            image.save(directory / f"{suffix}.png")
        except Exception as exc:
            self.logger.debug("Falha ao salvar screenshot de debug (%s): %s", suffix, exc)

    def _wheel_server_list_pulses(self, point: list[int], total_notches: int) -> None:
        """Divide o scroll do servidor em pulsos para Unity processar direito."""
        pulse = int(self.config.get("input.server_list.scroll_pulse_notches", -3) or -3)
        if pulse == 0 or (total_notches < 0 < pulse) or (total_notches > 0 > pulse):
            pulse = -3 if total_notches < 0 else 3
        delay = float(self.config.get("input.server_list.scroll_pulse_delay_seconds", 0.12) or 0.12)
        remaining = int(total_notches)
        while remaining:
            step = remaining if abs(remaining) <= abs(pulse) else pulse
            self.logger.info("Server list scroll pulse: step=%s remaining_before=%s", step, remaining)
            self._input().wheel_design(point, step, "server_list")
            remaining -= step
            self._human().sleep_floor(max(0.03, delay))

    def _select_character(self, state: GameStateReader) -> None:
        """Escolhe personagem lido da memoria e entra pela UI.

        A lista de personagens vem da memoria, mas a selecao continua sendo
        input real. Os pontos configurados devem mirar nos cards da direita da
        tela "PERSONAGENS"; clicar na pre-visualizacao grande da esquerda apenas
        refresca o modelo visual e nao entra no jogo.
        """
        characters = state.wait_for_characters(timeout=self.config.timeout("lobby_seconds"))
        lobby_before_select = state.wait_for_lobby_ui(
            timeout=self.config.timeout("lobby_seconds"),
            min_entries=0,
        )
        # A lista de personagens pode crescer por alguns frames enquanto o
        # lobby monta. Depois que MLobbyUI existe, relemos para escolher usando
        # um snapshot mais proximo da tela que recebera o clique. A re-leitura e
        # opcional: uma falha transitoria nao pode derrubar o relog inteiro.
        try:
            refreshed_characters = state.read_characters()
        except MemoryReadError:
            refreshed_characters = []
        if refreshed_characters:
            characters = refreshed_characters
        for character in characters:
            self._log_character(character)
        selected = self._choose_character(characters)
        self._log_lobby_ui_status(lobby_before_select)

        if self._memory_ui():
            self.logger.info(
                "Selecionando personagem por memória: slot=%s name=%r",
                selected.slot, selected.name,
            )
            if not state.select_character_by_memory(selected.slot):
                raise RuntimeError(
                    f"não consegui selecionar/entrar com o personagem slot={selected.slot} (memória)"
                )
            state.wait_for_game_ui(timeout=self.config.timeout("game_ui_seconds"))
            return
        self.logger.info(
            "Selecting character index=%s slot=%s name=%r level=%s",
            selected.index,
            selected.slot,
            selected.name,
            selected.level,
        )

        point = self._character_target_point(state, selected, characters)
        # O jogo abre a tela de personagens com um slot ja pre-selecionado
        # (normalmente o slot 0). Se o personagem-alvo JA e o selecionado, basta
        # UM clique para entrar (_confirm_character_entry faz esse clique). Se
        # estiver em outro slot, precisamos de DOIS cliques: um aqui para
        # selecionar e outro em _confirm_character_entry para entrar. Quando
        # selected_index e None/ilegivel, caimos no caminho seguro de 2 cliques.
        already_selected = lobby_before_select.selected_index in {selected.index, selected.slot}
        if already_selected:
            self.logger.info(
                "Character slot=%s index=%s ja esta selecionado; 1 clique para entrar.",
                selected.slot,
                selected.index,
            )
        else:
            self.logger.info(
                "Clicking to select character slot=%s index=%s point=%s",
                selected.slot,
                selected.index,
                point,
            )
            self._input().click_design(point, f"character[{selected.index}]")
            self._human().sleep(float(self.config.get("input.character_list.select_delay_seconds", 0.5) or 0))

            lobby_after_select = state.read_lobby_ui_status()
            self._log_lobby_ui_status(lobby_after_select)
            expected_selection_values = {selected.index, selected.slot}
            if (
                lobby_after_select.selected_index is not None
                and lobby_after_select.selected_index not in expected_selection_values
            ):
                self.logger.warning(
                    "Lobby selected_index=%s after click, expected one of %s. Entry click will still be tried.",
                    lobby_after_select.selected_index,
                    sorted(expected_selection_values),
                )

        self._confirm_character_entry(state, selected, point)

    def _character_click_point(self, selected: CharacterInfo) -> list[int]:
        """Resolve o ponto de clique do card do personagem na area direita.

        Coordenadas explicitas por slot sao preferidas porque continuam certas
        mesmo se a lista de memoria vier ordenada por slot. Quando nao ha ponto
        calibrado para aquele slot, usamos o primeiro card visivel e somamos a
        altura entre cards pelo indice escolhido.
        """
        slot_points = self.config.get("input.character_list.slot_points", {}) or {}
        if isinstance(slot_points, dict):
            for key in (str(selected.slot), str(selected.index)):
                point = slot_points.get(key)
                if isinstance(point, list) and len(point) >= 2:
                    return [int(point[0]), int(point[1])]

        first = self.config.get("input.character_list.first_item")
        row_height = int(self.config.get("input.character_list.row_height", 78))
        return [int(first[0]), int(first[1]) + selected.index * row_height]

    def _character_target_point(
        self,
        state: GameStateReader,
        selected: CharacterInfo,
        characters: list[CharacterInfo],
    ) -> list[int]:
        """Ponto on-screen do card do personagem, rolando a lista se preciso.

        Se o alvo cabe na pagina visivel, usa o ponto direto (honra slot_points).
        Senao, rola a lista de personagens ate o fim (Unity clampa = posicao
        deterministica) e mira contando de baixo, igual a lista de servidores.
        """
        total = len(characters)
        index = int(selected.index)
        visible_rows = int(self.config.get("input.character_list.visible_rows", 7) or 7)
        if index < visible_rows or total <= visible_rows:
            return self._character_click_point(selected)

        self._scroll_character_list_to_bottom(total)
        first = self.config.get("input.character_list.first_item")
        row_height = int(self.config.get("input.character_list.row_height", 78))
        from_bottom = (total - 1) - index
        target_row = (visible_rows - 1) - from_bottom
        target_row = max(0, min(visible_rows - 1, target_row))
        point = [int(first[0]), int(first[1]) + target_row * row_height]
        self.logger.info(
            "Personagem fora da pagina (index=%s total=%s): rolei e miro de baixo "
            "(from_bottom=%s target_row=%s point=%s)",
            index, total, from_bottom, target_row, point,
        )
        return point

    def _scroll_character_list_to_bottom(self, total: int) -> None:
        """Rola a lista de personagens ate o fim (o ScrollRect clampa no ultimo)."""
        anchor = self.config.get("input.character_list.scroll_anchor", [1035, 360])
        visible_rows = int(self.config.get("input.character_list.visible_rows", 7) or 7)
        overflow_rows = max(1, int(total) - visible_rows + 1)
        notches = -(overflow_rows * 6 + 12)  # margem alem do fim; clampa
        self.logger.info(
            "Scrolling character list to bottom: total=%s notches=%s", total, notches
        )
        self._input().move_design(anchor, "character_list_scroll_anchor")
        pulse = int(self.config.get("input.character_list.scroll_pulse_notches", -3) or -3)
        if pulse >= 0:
            pulse = -3
        delay = float(self.config.get("input.character_list.scroll_pulse_delay_seconds", 0.04) or 0.04)
        remaining = int(notches)
        while remaining:
            step = remaining if abs(remaining) <= abs(pulse) else pulse
            self._input().wheel_design(anchor, step, "character_list")
            remaining -= step
            self._human().sleep_floor(max(0.03, delay))
        settle = float(self.config.get("input.character_list.scroll_settle_seconds", 0.4) or 0)
        if settle > 0:
            self._human().sleep_floor(settle)

    def _entry_already_triggered(self, state: GameStateReader) -> bool:
        """Depois do clique de entrada: o personagem ja esta entrando no jogo?

        Se o GameUI comecou a montar (ponteiro existe, mesmo sem core_ready) ou o
        MLobbyUI foi destruido, a entrada ja foi acionada e qualquer clique/Enter
        extra cairia DENTRO do jogo (mexendo no personagem). Em erro de leitura,
        assume conservadoramente que sim: esperar e inocuo, clicar nao."""
        try:
            if state.read_game_ui_status().game_ui != 0:
                return True
            return state.read_lobby_ui_status().lobby_ui == 0
        except MemoryReadError:
            return True

    def _confirm_character_entry(
        self,
        state: GameStateReader,
        selected: CharacterInfo,
        character_point: list[int],
    ) -> None:
        """Aciona a entrada do personagem por input real, com fallbacks.

        A memoria confirma qual personagem existe e qual indice esta selecionado,
        mas entrar no jogo precisa passar pela UI normal. No MEGAMU, o gesto
        correto e: clicar uma vez no slot para selecionar, clicar outra vez no
        mesmo slot para entrar. Nenhum desses caminhos escreve CurrentCharacter.
        """
        total_timeout = self.config.timeout("game_ui_seconds")
        quick_wait = float(
            self.config.get("input.character_list.entry_wait_after_action_seconds", 4.0)
            or 4.0
        )
        deadline = time.monotonic() + total_timeout

        def remaining_timeout() -> float:
            return max(0.1, deadline - time.monotonic())

        def wait_after_entry_action(label: str) -> bool:
            wait_seconds = min(quick_wait, remaining_timeout())
            self.logger.info(
                "Waiting %.1fs for GameUI after %s (total remaining %.1fs)",
                wait_seconds,
                label,
                remaining_timeout(),
            )
            try:
                state.wait_for_game_ui(timeout=wait_seconds)
                return True
            except TimeoutError:
                return False

        def wait_until_entry_loads(label: str) -> bool:
            """Espera o GameUI apos uma acao de entrada. Se a janela curta expirar
            mas a memoria indicar que a entrada JA foi acionada (lobby destruido /
            GameUI montando), continua esperando em vez de devolver o controle aos
            fallbacks — qualquer clique/Enter extra cairia DENTRO do jogo."""
            current = label
            while True:
                if wait_after_entry_action(current):
                    return True
                if remaining_timeout() <= 0.1:
                    return False
                if not self._entry_already_triggered(state):
                    return False  # ainda na tela de personagens: fallbacks podem agir
                self.logger.info(
                    "Entrada ja acionada (lobby fechado/GameUI montando); "
                    "suprimindo fallbacks de input e aguardando GameUI."
                )
                current = "entry already in progress"

        def entry_in_progress(fallback_label: str) -> bool:
            if self._entry_already_triggered(state):
                self.logger.info(
                    "Entrada ja acionada; suprimindo fallback '%s' para nao "
                    "clicar dentro do jogo.",
                    fallback_label,
                )
                return True
            return False

        # Em modo sem monitor, Enter via mensagens é mais confiável que duplo-clique.
        if self.config.get("input.character_list.confirm_with_enter", False) or bool(
            self.config.get("input.headless.enabled", False)
        ):
            self.logger.info("Pressing Enter to enter selected character")
            self._input().press_enter()
            if wait_until_entry_loads("Enter"):
                return
        else:
            # Caminho principal confirmado pelo usuario: o segundo clique no
            # mesmo slot do personagem selecionado aciona a entrada no jogo.
            self._human().sleep(float(self.config.get("input.character_list.entry_delay_seconds", 0.2) or 0))
            self.logger.info(
                "Clicking selected character again to enter slot=%s index=%s point=%s",
                selected.slot,
                selected.index,
                character_point,
            )
            self._input().click_design(character_point, f"character[{selected.index}] enter")
            if wait_until_entry_loads("second character click"):
                return

        if (
            self.config.get("input.character_list.entry_use_button_fallback", False)
            and time.monotonic() < deadline
            and not entry_in_progress("entry button")
        ):
            entry_button = self.config.get("input.character_list.entry_button")
            self.logger.info("Second character click did not load GameUI yet; trying entry button point=%s", entry_button)
            self._input().click_design(entry_button, "character_entry_fallback")
            if wait_until_entry_loads("entry button fallback"):
                return

        if (
            self.config.get("input.character_list.entry_try_enter_fallback", True)
            and time.monotonic() < deadline
            and not entry_in_progress("Enter")
        ):
            self.logger.info("Character entry click did not load GameUI yet; trying Enter fallback")
            self._input().press_enter()
            if wait_until_entry_loads("Enter fallback"):
                return

        if (
            self.config.get("input.character_list.entry_try_extra_slot_click_fallback", True)
            and time.monotonic() < deadline
            and not entry_in_progress("extra slot click")
        ):
            gap = float(self.config.get("input.character_list.double_click_gap_seconds", 0.12) or 0.12)
            self.logger.info(
                "Entry fallbacks did not load GameUI yet; clicking character slot again slot=%s index=%s point=%s",
                selected.slot,
                selected.index,
                character_point,
            )
            self._input().click_design(character_point, f"character[{selected.index}] extra_enter_click")
            self._human().sleep_floor(max(0.03, gap))
            if wait_until_entry_loads("extra character click"):
                return

        self.logger.info("Waiting for GameUI with remaining timeout after entry fallbacks")
        state.wait_for_game_ui(timeout=remaining_timeout())

    def _activate_helper(
        self,
        state: GameStateReader,
        fire: Callable[[], bool | None],
        *,
        label: str,
    ) -> bool:
        """Liga o Helper de forma CONSISTENTE: gate de skills -> dispara -> confirma -> re-tenta.

        Uma única rotina para os dois caminhos (memória e HOME); só a primitiva `fire`
        muda. Princípios:
        - NUNCA dispara antes das skills carregarem (senão o jogo aborta com "you don't
          selected any skill"). O gate é o sinal estrito (skills do PRÓPRIO personagem)
          quando `helper_require_own_skills`, senão o sinal frouxo (compat).
        - Confirma SEMPRE pelo flag autoritativo (read_helper_enabled), não pelo retorno
          do disparo (HOME, por ex., não retorna nada).
        - Idempotente: se já está ligado (ex.: parking com auto-helper), não dispara.
        - Safezone × ainda-carregando: `fire()` que retorna False explícito é o jogo
          RECUSANDO; com as skills já carregadas isso é provável safezone (cidade). Aí
          re-tenta pouquíssimas vezes (cobre "mundo a meio-carregar" logo após as skills)
          e conclui — sem loop infinito numa safezone. Retorno None (HOME) / flag ainda
          off -> re-tenta até o deadline.
        - Crash-safety: `fire()` pode levantar MainThreadStuck/MemoryReadError; NÃO são
          capturados aqui (propagam p/ o run() reiniciar o cliente — re-sequestrar uma
          thread travada CRASHA o jogo).
        Retorna True se o Helper ficou ligado; False caso contrário (best-effort: o
        chamador segue para o chat de qualquer forma)."""
        require_own = bool(self.config.get("automation.helper_require_own_skills", True))
        skills_wait = float(self.config.get("automation.helper_skills_wait_seconds", 20.0) or 0)
        deadline_s = float(self.config.get("automation.helper_activate_deadline_seconds", 30.0) or 0)
        retry_gap = float(self.config.get("automation.helper_retry_gap_seconds", 1.5) or 0)
        safezone_settle = float(self.config.get("automation.helper_safezone_confirm_seconds", 2.0) or 0)
        confirm_delay = float(self.config.get("automation.helper_confirm_delay_seconds", 0.4) or 0)

        if require_own:
            skills_ready, wait_skills = state.read_own_skills_loaded, state.wait_for_own_skills_loaded
        else:
            skills_ready, wait_skills = state.read_skills_loaded, state.wait_for_skills_loaded

        deadline = time.monotonic() + max(0.0, deadline_s)
        refusals = 0
        while True:
            if state.read_helper_enabled():
                self.logger.info("Helper já está ligado [%s].", label)
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            # GATE: nunca dispara sem as skills (evita o erro "you don't selected any skill").
            if not skills_ready():
                budget = min(skills_wait, remaining) if skills_wait > 0 else remaining
                wait_skills(budget)
                if not skills_ready():
                    self.logger.warning(
                        "Helper [%s]: skills não confirmaram; não disparo (evita erro de skill).",
                        label,
                    )
                    break
            result = fire()  # MainThreadStuck/MemoryReadError PROPAGAM (restart pelo run()).
            if confirm_delay > 0:
                time.sleep(confirm_delay)
            if state.read_helper_enabled():
                self.logger.info("Helper ligado e confirmado [%s].", label)
                return True
            if result is False:
                # O jogo RECUSOU o disparo. Como as skills já carregaram, é provável
                # safezone (cidade) — mas damos uma 2a chance (mundo a meio-carregar)
                # antes de desistir, para não deixar um mapa de farm sem Helper.
                refusals += 1
                if safezone_settle > 0:
                    time.sleep(safezone_settle)
                if state.read_helper_enabled():
                    return True
                if refusals >= 2:
                    self.logger.info(
                        "Helper não ligou [%s] (recusado %d× com skills prontas — provável safezone).",
                        label, refusals,
                    )
                    return False
                continue
            # Retorno None (HOME) ou disparo sem confirmação: re-tenta até o deadline.
            if time.monotonic() >= deadline:
                break
            if retry_gap > 0:
                time.sleep(retry_gap)
        self.logger.warning(
            "Helper não ligou [%s] dentro de %.0fs; seguindo para o chat.", label, deadline_s
        )
        return False

    def _start_helper(self, state: GameStateReader) -> None:
        """Depois de entrar no jogo, liga o Helper e opcionalmente envia /offattack.

        O Helper é ligado ASSIM QUE as skills do personagem carregam (gate estrito +
        confirma-e-re-tenta em _activate_helper), DESACOPLADO do settle longo do chat:
        em mapa forte cada segundo conta, então não esperamos o settle de crash do chat
        para ligar o Helper. O settle longo (gate do onClick do chat) vale SÓ antes do
        chat, e SÓ sem parking (o parking já assenta/confirma a chegada)."""
        status = state.wait_for_game_ui(timeout=self.config.timeout("game_ui_seconds"))
        self.logger.info(
            "Game UI ready: core_ready=%s strict_ready=%s",
            status.core_ready,
            status.ready,
        )

        parked = False
        if self._memory_ui():
            # PARKING: personagem COM coordenada é GARANTIDO numa coordenada configurada
            # ANTES do Helper/chat. _do_parking decide pela POSIÇÃO: já no spot -> não
            # anda; fora -> anda e CONFIRMA a chegada. Se não confirmar, LEVANTA
            # ParkingNotReachedError -> o Helper e TODO o chat (incl. /offattack) são
            # pulados (nunca /offattack fora do spot). Parking só roda com a feature
            # LIGADA (automation.move_enabled) — desligar pula o parking (ex.: RVAs de
            # movimento stale que crashariam o cliente). A espera de ~1h pós-morte é
            # garantida pelo hold do orquestrador (adia o relog), não aqui.
            parking = (
                self._parking_targets()
                if self.config.get("automation.move_enabled", False) else None
            )
            if parking:
                self._do_parking(state, parking)
                parked = True
            # No modo memória o gate é SÓ o memory_ui_start_helper (o "Pressionar HOME"
            # é do caminho FÍSICO). _activate_helper faz o gate de skills internamente,
            # então o Helper liga ASSIM QUE as skills chegam (sem o settle longo).
            if self.config.get("automation.memory_ui_start_helper", True):
                if self.config.get("automation.memory_ui_helper_force_enable", False):
                    # Fallback: EnableHelper FORÇADO (liga até em safezone). Só se o
                    # clique não funcionar no build.
                    self._activate_helper(state, state.start_helper_via_memory, label="memory/force-enable")
                else:
                    # Padrão: SIMULA O CLIQUE no HelperStartButton — passa pela validação
                    # do jogo (RECUSA em safezone; liga em mapa de farm).
                    self._activate_helper(state, state.press_helper_start_button, label="memory/start-button")
            else:
                # Helper desligado no modo memória (toggle nas Configurações) — segue
                # direto p/ o chat. Útil p/ testar se o EnableHelper afeta o cliente.
                self.logger.info("Helper NÃO ligado no relog por memória (desativado nas configurações).")
        elif self.config.get("automation.start_helper", True):
            # Caminho FÍSICO (tecla HOME). Logo apos a UI subir o cliente pode ainda nao
            # aceitar o hotkey; espera um pouco e garante o foco da janela antes do HOME.
            open_delay = float(self.config.get("automation.helper_open_delay_seconds", 1.0) or 0)
            if open_delay > 0:
                time.sleep(open_delay)
            self.window_controller.bring_to_front()
            hold = float(self.config.get("automation.helper_key_hold_seconds", 0.06) or 0)

            def _press_home() -> None:
                # HOME não retorna nada -> a confirmação é 100% pelo flag (read_helper_enabled).
                self.logger.info("Pressing HOME to open/start Helper (hold=%.2fs)", hold)
                self._input().press_home(hold_seconds=hold)
                return None

            self._activate_helper(state, _press_home, label="physical/home")
            # O helper abre com animacao; sem essa folga o 1o comando de chat se
            # perde (o Enter cai no helper, nao no chat).
            time.sleep(float(self.config.get("automation.helper_settle_seconds", 1.5) or 0))

        # SETTLE DO CHAT (gate de crash do onClick por memória): mandar /comando cedo
        # demais — mundo a meio-conectar — faz o onClick do chat NÃO retornar (trava a
        # thread, cliente reinicia). Vale SÓ no modo memória (o chat por TECLADO do modo
        # físico não tem esse risco), SÓ antes do chat e SÓ sem parking (o parking já
        # assentou/confirmou a chegada). É separado do Helper de propósito: o Helper já
        # ligou assim que as skills chegaram. Compat: chat_world_settle_seconds (se
        # setado) > memory_ui_world_settle_seconds (chave antiga, agora gate do chat).
        if self._memory_ui() and not parked:
            chat_settle = self.config.get("automation.chat_world_settle_seconds", None)
            if chat_settle is None:
                chat_settle = self.config.get("automation.memory_ui_world_settle_seconds", 12.0)
            chat_settle = float(chat_settle or 0)
            if chat_settle > 0:
                self.logger.info("Aguardando %.1fs o mundo assentar antes do chat.", chat_settle)
                time.sleep(chat_settle)
        self._send_chat_commands(state)

    def _send_chat_commands(self, state: GameStateReader) -> None:
        """Digita no chat os comandos habilitados, na ordem da lista.

        Cada comando: abre o chat (Enter), espera o campo focar, digita e envia
        (Enter). /offattack costuma ser o ultimo, pois volta para a tela de login.
        Os tempos sao configuraveis porque o jogo perde input enviado rapido demais.
        Apos enviar /offattack, valida que o cliente realmente voltou ao login;
        se nao voltar, o personagem esta em safezone (offattack recusado).
        """
        commands = self.config.get("automation.chat_commands", []) or []
        if not isinstance(commands, list):
            return
        open_delay = float(self.config.get("automation.chat_open_delay_seconds", 0.35) or 0)
        send_delay = float(self.config.get("automation.chat_send_delay_seconds", 0.12) or 0)
        between = float(self.config.get("automation.chat_command_delay_seconds", 1.0) or 0)
        # Status atual do personagem (vem do backend no relog; vazio em run/Testar).
        current_status = str(self.config.get("selection.character.status", "") or "").strip().lower()
        offattack_sent = False
        party_given = False
        # ZEN: lê o "dinheiro" agora que o char está no mundo (inventário populado) e ANTES
        # de qualquer /offattack (que tira o char do mundo). Best-effort: leitura simples de
        # memória, nunca quebra o relog. O orquestrador decide se avisa (limiar + Telegram).
        try:
            self.last_zen = state.read_zen()
            if self.last_zen is not None:
                # CALIBRAÇÃO: loga os 3 candidatos de moeda do inventário (0x5C=Ruud já
                # confirmado; ZEN é 0x58 ou 0x60). Compare 'candidatos' com o ZEN da TELA
                # p/ cravar o offset; depois removemos este log extra.
                cands = state.read_zen_candidates()
                self.logger.info("ZEN do personagem: %s (usando 0x%X; candidatos=%s)",
                                 f"{self.last_zen:,}", UserInventoryOffsets.ZEN, cands)
        except Exception as exc:  # noqa: BLE001
            self.logger.debug("Não consegui ler o ZEN: %s", exc)
        for command in commands:
            if not isinstance(command, dict) or not command.get("enabled"):
                continue
            text = str(command.get("text") or "").strip()
            if not text:
                continue
            # Filtro opcional por status: se o comando declara status, so envia
            # quando o status atual casa (case-insensitive). Sem status = sempre.
            allowed = self._command_status_set(command.get("status"))
            if allowed and current_status not in allowed:
                self.logger.info(
                    "Pulando comando %r: status atual %r nao esta em %s",
                    text, current_status or "(desconhecido)", sorted(allowed),
                )
                continue
            # DAR PT ao grupo ANTES do /offattack: o char já mandou os comandos anteriores
            # (incl. /re auto, que habilita offattack na PT) e está no spot, com os vizinhos
            # do grupo por perto. Best-effort (nunca quebra o relog).
            if not party_given and "offattack" in text.lower():
                self._give_party_to_group(state)
                party_given = True
            self.logger.info("Enviando comando no chat: %s", text)
            if self._memory_ui():
                # Sem monitor: escreve no InputField do chat e dá Press no Enviar.
                state.send_chat_via_memory(text)
            else:
                self._input().press_enter()          # abre o chat
                time.sleep(open_delay)
                self._input().type_text(text)
                time.sleep(send_delay)
                self._input().press_enter()           # envia
            if "offattack" in text.lower():
                offattack_sent = True
            if between > 0:
                time.sleep(between)

        if offattack_sent:
            self._verify_offattack_returned_to_login(state)

    def _give_party_to_group(self, state: GameStateReader) -> None:
        """PEDE PT: se o char NÃO está em party, pede para ENTRAR na PT do seu grupo santa.

        Mecânica do jogo: quem está FORA da PT ENTRA pedindo (com a MESMA senha do /re auto),
        SEM depender de convite de líder; quem JÁ está em PT não precisa pedir (e a liderança
        troca a cada relog, então não há líder fixo). Os nicks vêm em
        selection.character.party_mates (ANCHOR 1º) — o orquestrador já filtrou por party_enabled
        + grupo ligado + só santa. Tenta cada colega POR PERTO e PARA no 1º que faz entrar.
        Best-effort: nunca quebra o relog. Pré: o char já mandou /re auto (a senha)."""
        raw = self.config.get("selection.character.party_mates", None) or []
        char_name = str(self.config.get("selection.character.name", "") or "").strip()
        mates = [str(m).strip() for m in raw if isinstance(raw, list) and str(m).strip()]
        if not mates:
            return
        want = {m.lower() for m in mates}
        try:
            info = state.read_party()
            # Guarda os membros observados p/ o orquestrador saber quem já está na PT do grupo.
            self.last_party_members = list(info.get("members") or [])
            # O "QUANDO": só pede se NÃO está em PT (já estando, não há o que pedir).
            if info.get("in_party"):
                self.logger.info("Party: '%s' já está em PT (%s) — não pede.", char_name, self.last_party_members)
                return
            # O alvo precisa estar CARREGADO no mundo (viewport) p/ termos o servercode do
            # pacote. Logo após entrar, o servidor pode ainda não ter mandado os bodies
            # vizinhos, então tenta algumas vezes com espera curta e faz um CENSO (loga o que
            # está visível) p/ diagnosticar. Pede ao colega presente (anchor/in-PT 1º — já vem
            # ordenado do orquestrador) e PARA assim que in_party=True.
            wait_budget = float(self.config.get("automation.party_wait_seconds", 6.0) or 6.0)
            deadline = time.monotonic() + max(0.0, wait_budget)
            attempt = 0
            last_census: list[str] = []
            while True:
                attempt += 1
                last_census = state.world_body_names()
                present = [m for m in mates if m.lower() in {c.strip().lower() for c in last_census}]
                self.logger.info(
                    "Party: censo de vizinhos (tent. %d): %d corpo(s)=%s; colegas presentes=%s",
                    attempt, len(last_census), last_census, present,
                )
                for mate in present:
                    sent, _ = state.request_party_by_nick([mate])
                    if not sent:
                        continue  # sumiu entre o censo e o pedido
                    time.sleep(1.0)  # deixa o servidor processar o pedido
                    info = state.read_party()
                    self.last_party_members = list(info.get("members") or [])
                    if info.get("in_party"):
                        self.logger.info("Party: '%s' entrou na PT pedindo a %r (membros=%s).",
                                         char_name, mate, self.last_party_members)
                        return
                if time.monotonic() >= deadline:
                    break
                time.sleep(1.2)  # espera o servidor mandar os vizinhos e tenta de novo
            if any(m.lower() in {c.strip().lower() for c in last_census} for m in want):
                self.logger.info(
                    "Party: '%s' pediu PT mas não entrou (colega visível, pedido não surtiu).", char_name
                )
            else:
                self.logger.info(
                    "Party: '%s' não deu PT — nenhum colega do grupo visível no mundo após %.0fs "
                    "(censo final=%s). Os mates podem não estar carregados no viewport deste cliente.",
                    char_name, wait_budget, last_census,
                )
        except Exception as exc:
            # Best-effort: a PT é opcional; um erro aqui (ou crash do off_thread_call) não pode
            # abortar o relog. Se o cliente morreu, o /offattack seguinte vai surfar o erro.
            self.logger.warning("Party: falha ao dar PT p/ '%s' (segue sem PT): %s", char_name, exc)

    @staticmethod
    def _command_status_set(status: Any) -> set[str]:
        """Normaliza o filtro de status de um comando (lista/str) p/ set minusculo."""
        if not status:
            return set()
        values = status if isinstance(status, list) else [status]
        return {str(s).strip().lower() for s in values if str(s).strip()}

    def _verify_offattack_returned_to_login(self, state: GameStateReader) -> None:
        """Confirma que o /offattack tirou o cliente do jogo (voltou a tela de contas).

        Fluxo normal: ao dar /offattack, o launcher volta para a tela de CONTAS
        (ACCOUNT_LIST, ja em LOGIN_USABLE_STATES), de onde o proximo login parte.
        Em safezone o servidor recusa o /offattack e o cliente segue no jogo; ao
        fechar, a conta cai. Detectamos pela memoria (mesmo caminho do helper): se o
        LoginUI nao chega a um estado de login/contas em poucos segundos, e safezone.
        """
        timeout = float(self.config.get("automation.offattack_confirm_seconds", 6.0) or 6.0)
        try:
            state.wait_for_state(
                lambda snapshot: snapshot.state in LOGIN_USABLE_STATES,
                timeout=timeout,
                label="account screen after /offattack",
            )
            self.logger.info("/offattack confirmado: cliente voltou para a tela de contas.")
        except TimeoutError as exc:
            # /offattack recusado = safezone de verdade (coordenada errada / spot inválido).
            # O parking agora acontece ANTES do /offattack (em _do_parking), então aqui
            # é só a classificação de safezone (o orquestrador fecha o cliente, como hoje).
            raise SafezoneError(
                f"cliente nao voltou a tela de contas {int(timeout)}s apos /offattack (safezone)"
            ) from exc

    def _parking_targets(self) -> dict | None:
        """Config de parking do personagem atual (selection.character.name), normalizada:
        `{"map_index": int|None, "move_token": str, "coords": [[x,y],...]}`. None se não
        houver. Retrocompat: valor antigo `[[x,y],...]` -> map_index=None (sem troca de mapa)."""
        char_name = str(self.config.get("selection.character.name", "") or "").strip()
        if not char_name:
            return None
        targets_map = self.config.get("automation.move_targets", {}) or {}
        for key, value in targets_map.items():
            if str(key).strip().lower() == char_name.lower():
                return self._normalize_parking(value)
        return None

    @staticmethod
    def _normalize_parking(raw: Any) -> dict | None:
        """Normaliza move_targets[char] — dict novo {map_index,move_token,coords} OU a
        lista antiga [[x,y],...]. None se não houver nenhuma coordenada válida."""
        if isinstance(raw, dict):
            raw_coords = raw.get("coords") or []
            mi = raw.get("map_index", None)
            try:
                map_index = int(mi) if mi is not None and str(mi).strip() != "" else None
            except (TypeError, ValueError):
                map_index = None
            token = str(raw.get("move_token", "") or "").strip()
        else:
            raw_coords, map_index, token = (raw or []), None, ""
        coords = [
            [int(c[0]), int(c[1])]
            for c in raw_coords
            if isinstance(c, (list, tuple)) and len(c) >= 2
        ]
        if not coords:
            return None
        return {"map_index": map_index, "move_token": token, "coords": coords}

    @staticmethod
    def _at_target(pos: tuple[int, int], targets: list, dist: int) -> bool:
        """True se `pos` está a `dist` tiles de ALGUMA das coordenadas-alvo."""
        for t in targets:
            try:
                if abs(pos[0] - int(t[0])) <= dist and abs(pos[1] - int(t[1])) <= dist:
                    return True
            except (TypeError, ValueError, IndexError):
                continue
        return False

    @staticmethod
    def _filter_outlier_targets(targets: list, radius: int) -> list[list[int]]:
        """Remove coords claramente FORA do grupo de farm (typos/outliers, ex.: (220,218)
        numa lista de (218-220,115-118)) — assim o sorteio nunca manda o char pra longe.

        Centro = MEDIANA de x e de y (robusta a 1 outlier); mantém só coords com
        |x-cx| <= radius e |y-cy| <= radius (Chebyshev, reusa move_same_region_radius).
        Fallbacks (não filtra): radius<=0, ou <=2 coords (sem como definir "grupo"), ou se o
        filtro zerar a lista. Saneia para pares [x,y] int."""
        clean: list[list[int]] = []
        for t in targets:
            try:
                clean.append([int(t[0]), int(t[1])])
            except (TypeError, ValueError, IndexError):
                continue
        if radius <= 0 or len(clean) <= 2:
            return clean
        xs = sorted(c[0] for c in clean)
        ys = sorted(c[1] for c in clean)
        n = len(clean)
        cx = xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2
        cy = ys[n // 2] if n % 2 else (ys[n // 2 - 1] + ys[n // 2]) / 2
        kept = [c for c in clean if abs(c[0] - cx) <= radius and abs(c[1] - cy) <= radius]
        return kept if kept else clean

    def _read_position_stable(
        self, state: GameStateReader, attempts: int = 4, delay: float = 0.25
    ) -> tuple[int, int] | None:
        """Lê a posição ATUAL (estrita — só Coordinates/LastServer, NUNCA o destino do
        andar) tentando algumas vezes até vir não-nula. Uma única leitura pode falsear
        "fora do spot" por flicker (0,0)->None logo após o login. None se não conseguir."""
        for _ in range(max(1, attempts)):
            pos = state.read_player_position_strict()
            if pos:
                return pos
            time.sleep(delay)
        return None

    def _wait_position_changed(
        self, state: GameStateReader, pre_pos: tuple[int, int] | None, timeout: float,
        min_delta: int = 3,
    ) -> bool:
        """Espera a posição ESTÁVEL diferir de `pre_pos` além de `min_delta` tiles
        (sinal de TELEPORTE do /move). True ao confirmar; False no timeout. Se `pre_pos`
        é None (não deu pra ler antes), qualquer posição estável conta como mudança."""
        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() < deadline:
            pos = state.read_player_position_strict()
            if pos:
                if pre_pos is None:
                    return True
                if abs(pos[0] - pre_pos[0]) > min_delta or abs(pos[1] - pre_pos[1]) > min_delta:
                    return True
            time.sleep(0.5)
        return False

    def _move_via_token(
        self, state: GameStateReader, char_name: str, target_map: int | None, token: str,
        pre_pos: tuple[int, int] | None,
    ) -> None:
        """Troca de MAPA/variação por memória enviando "/move <token>" (ver move_to_map:
        por chat por padrão; fast-path por RVA se fixado).

        SEMPRE envia o /move (o chamador só chama quando o char NÃO está no spot). Por que
        não confiar em `cur == target_map`: as variações (elbeland, elbeland2, elbeland3)
        compartilham o MESMO WorldIndex, então o índice não distingue uma da outra e um
        curto-circuito por WorldIndex pularia o teleporte. Confirmação:
        - cross-map (target_map setado e cur != target_map): por WorldIndex (wait_world_ready).
        - variação (mesmo WorldIndex, ou target_map None): por MUDANÇA DE POSIÇÃO (o
          WorldIndex não muda -> wait_world_ready retornaria na hora). A ETAPA 2 (coordenada)
          é a confirmação final de qualquer modo.
        Não confirmou -> ParkingNotReachedError (nunca /offattack no lugar errado)."""
        from .config_manager import map_name
        max_attempts = max(1, int(self.config.get("automation.move_max_attempts", 3) or 3))
        ready_timeout = float(self.config.get("automation.move_arrival_timeout_seconds", 90.0) or 90.0)
        cur = state.read_current_map()
        cross_map = target_map is not None and cur != target_map
        dest = (
            f"mapa {target_map} ({map_name(target_map)})" if cross_map
            else f"variação {token!r} (mesmo WorldIndex)"
        )
        for attempt in range(1, max_attempts + 1):
            self.logger.info(
                "Parking: '%s' no mapa %s; /move %r -> %s (tentativa %d/%d).",
                char_name, cur, token, dest, attempt, max_attempts,
            )
            try:
                state.move_to_map(token)
            except MemoryReadError as exc:
                # /move falhou (chat indisponível e RVA CommandManager.MoveCmd ausente):
                # não dá pra garantir o mapa -> aborta (nunca /offattack no mapa errado).
                raise ParkingNotReachedError(
                    f"'{char_name}': /move por memória indisponível "
                    f"(chat falhou; CommandManager.MoveCmd não fixado): {exc}"
                ) from exc
            if cross_map:
                if state.wait_world_ready(ready_timeout, target_map=target_map):
                    self.logger.info(
                        "Parking: '%s' chegou no mapa %d (%s).", char_name, target_map, map_name(target_map)
                    )
                    return
                cur = state.read_current_map()
                self.logger.warning(
                    "Parking: '%s' não confirmou o mapa %d (atual=%s) na tentativa %d/%d.",
                    char_name, target_map, cur, attempt, max_attempts,
                )
            else:
                if self._wait_position_changed(state, pre_pos, ready_timeout):
                    self.logger.info(
                        "Parking: '%s' teleportou pela variação %r (posição mudou de %s).",
                        char_name, token, pre_pos,
                    )
                    return
                self.logger.warning(
                    "Parking: '%s' /move %r não mudou a posição (pre=%s) na tentativa %d/%d.",
                    char_name, token, pre_pos, attempt, max_attempts,
                )
        raise ParkingNotReachedError(
            f"'{char_name}' não confirmou o /move {token!r} após {max_attempts} tentativa(s) "
            f"(cross_map={cross_map}, pre_pos={pre_pos})"
        )

    def _do_parking(self, state: GameStateReader, parking: dict) -> None:
        """GARANTE o parking char no MAPA/variação + na COORDENADA configurados antes do chat.

        0. Já no spot (coordenada): não /move nem anda — a coordenada é a verdade do
           "estou estacionado" (funciona mesmo com variações de mesmo WorldIndex).
        1. Mapa/variação: com `move_token`, SEMPRE /move quando fora do spot (o WorldIndex
           não distingue elbeland/2/3). Confirma cross-map por WorldIndex e variação por
           mudança de posição. Sem token e fora do mapa base -> ParkingNotReachedError.
        2. Coordenada: FORA do spot -> world-settle e, até `move_max_attempts` vezes,
           sorteia UMA coordenada (+jitter), anda e CONFIRMA a chegada (leitura estrita)
           contra TODAS as coordenadas.
        - Não confirmou (mapa/variação errado, movimento indisponível, barreira, não
          engatou): ParkingNotReachedError -> Helper e TODO o chat (incl. /offattack) são
          pulados. NUNCA /offattack fora do mapa+spot. O orquestrador re-tenta e,
          persistindo, marca a conta como problemática."""
        char_name = str(self.config.get("selection.character.name", "") or "").strip() or "(sem nome)"
        targets = parking["coords"]
        target_map = parking.get("map_index")
        token = parking.get("move_token") or ""
        distance = int(self.config.get("automation.move_distance", 1) or 1)
        jitter = int(self.config.get("automation.move_jitter", 0) or 0)
        # O char pousa a até `jitter` da coordenada exata -> a tolerância de confirmação
        # inclui o jitter (senão um pouso legítimo seria visto como "fora do spot").
        tolerance = distance + max(0, jitter)
        region_radius = int(self.config.get("automation.move_same_region_radius", 40) or 0)

        # FILTRA coords claramente fora do grupo de farm (typos/outliers, ex.: (220,218) numa
        # lista de (218-220,115-118)) ANTES de tudo — assim o sorteio E os checks de spot/
        # região nunca usam um alvo longe (que mandaria o char pro lugar errado). Vale p/ as
        # ETAPAS 0/1/2. Loga as ignoradas p/ dar pra corrigir na fonte (a config do usuário).
        filtered = self._filter_outlier_targets(targets, region_radius)
        dropped = [c for c in self._filter_outlier_targets(targets, 0) if c not in filtered]
        if dropped:
            self.logger.warning(
                "Parking: '%s' ignorando %d coord(s) fora do grupo (provável typo): %s",
                char_name, len(dropped), dropped,
            )
        targets = filtered

        # World-settle ANTES DE TUDO: a posição e as ações por memória só são confiáveis com
        # o mundo conectado. Lendo cedo demais, a posição vem None (a decisão de região e o
        # "já no spot" ficam CEGOS) e o /move/auto-move por memória pode travar/derrubar o
        # cliente. Parking só roda em char de safezone -> a espera é inofensiva (não morre).
        settle = float(self.config.get("automation.memory_ui_world_settle_seconds", 2.0) or 0)
        if settle > 0:
            self.logger.info("Aguardando %.1fs o mundo carregar antes do parking.", settle)
            time.sleep(settle)

        # ── ETAPA 0: já no spot? A COORDENADA é a verdade do "estou estacionado" —
        # funciona mesmo quando a variação (elbeland3) compartilha o WorldIndex com a
        # origem (elbeland). Já no lugar -> não /move nem anda (não re-teleporta no relog).
        pos = self._read_position_stable(state)
        if pos and self._at_target(pos, targets, tolerance):
            self.logger.info(
                "Parking: '%s' já está no spot %s (tol<=%d) — sem /move nem andar.",
                char_name, pos, tolerance,
            )
            return

        # DECISÃO DE REGIÃO (3 níveis por distância): elbeland e elbeland3 dividem o
        # WorldIndex, então a memória não distingue a variação. Mas a safezone fica LONGE
        # do spot de farm -> a DISTÂNCIA distingue "ainda na ÁREA de farm (elbeland3)" de
        # "longe (safezone/variação errada)". Dentro do raio -> só anda (NÃO /move, evita
        # re-teleportar enquanto farma). Fora -> /move. pos ilegível -> trata como longe
        # (padrão seguro: /move). Raio 0 -> desliga o nível "só anda" (sempre /move).
        # (region_radius já lido no topo, junto do filtro de outliers.)
        in_region = bool(pos and region_radius > 0 and self._at_target(pos, targets, region_radius))

        # ── ETAPA 1: garantir o MAPA/variação certos (troca por memória). NÍVEL 2: se já
        # está na ÁREA de farm (in_region), PULA o /move e só anda. NÍVEL 3: longe (fora do
        # raio) e com TOKEN -> SEMPRE /move (o WorldIndex não distingue elbeland/2/3). Sem
        # token, só dá pra exigir o mapa base (cross-map precisa de token).
        if in_region:
            self.logger.info(
                "Parking: '%s' já na área de farm %s (raio<=%d) — só anda, sem /move.",
                char_name, pos, region_radius,
            )
        elif token:
            self._move_via_token(state, char_name, target_map, token, pre_pos=pos)
        elif target_map is not None:
            cur = state.read_current_map()
            if cur != target_map:
                from .config_manager import map_name
                raise ParkingNotReachedError(
                    f"'{char_name}': mapa atual {cur} != alvo {target_map} ({map_name(target_map)}) "
                    "e sem 'token de /move' configurado para trocar de mapa."
                )

        # ── ETAPA 2: ANDAR até a coordenada EXATA. Chegamos aqui só quando NÃO estávamos no
        # spot na ETAPA 0 (parado já teria retornado lá). Após o /move o char nasce no SPAWN
        # da variação, que pode cair PERTO mas não EM CIMA da coord de farm -> SEMPRE andamos
        # para garantir o ponto exato (NÃO aceitamos o spawn "dentro da tolerância" como spot;
        # senão o helper farmaria do lugar errado). O world-settle já foi feito no topo.
        pos = self._read_position_stable(state)
        method = str(self.config.get("automation.move_method", "Move.AutoMoveToCoord") or "Move.AutoMoveToCoord")
        # Auto-move CONTÍNUO: liga AutoMoveWorking e o jogo dirige o char até a Coord. Teto
        # generoso (caminhadas longas ~80s); o no_progress do wait_until_arrived desiste
        # cedo se a posição travar (não engatou/barreira), aí re-tentamos.
        arrival_timeout = max(180.0, float(self.config.get("automation.move_arrival_timeout_seconds", 90.0) or 90.0))
        auto_type = int(self.config.get("automation.move_auto_type", 0) or 0)
        auto_helper = bool(self.config.get("automation.move_auto_helper", False))
        max_attempts = max(1, int(self.config.get("automation.move_max_attempts", 3) or 3))

        last_pos = pos
        for attempt in range(1, max_attempts + 1):
            chosen = random.choice(targets)
            x, y = int(chosen[0]), int(chosen[1])
            if jitter > 0:
                x += random.randint(-jitter, jitter)
                y += random.randint(-jitter, jitter)
            try:
                self.logger.info(
                    "Parking: '%s' tentativa %d/%d auto-move %s -> (%d, %d) via %s "
                    "(jitter=%d, type=%d, helper=%s). Estado: %s",
                    char_name, attempt, max_attempts, last_pos, x, y, method,
                    jitter, auto_type, auto_helper, state.read_move_state(),
                )
                state.move_player_to(x, y, method=method, auto_type=auto_type, auto_helper=auto_helper)
                state.wait_until_arrived(
                    x, y, distance=distance, timeout_s=arrival_timeout, no_progress_s=6.0
                )
            except MemoryReadError as exc:
                # Movimento por memória indisponível (chamadas remotas off / RVA stale):
                # sem como garantir o spot -> aborta (não /offattack fora do lugar).
                raise ParkingNotReachedError(
                    f"'{char_name}': movimento por memória indisponível "
                    f"(ligue memory.allow_remote_calls / modo sem monitor): {exc}"
                ) from exc
            # CONFIRMA a chegada contra TODAS as coordenadas (não só a escolhida).
            last_pos = self._read_position_stable(state)
            if last_pos and self._at_target(last_pos, targets, tolerance):
                self.logger.info(
                    "Parking: '%s' confirmado no spot %s (tol<=%d) após %d tentativa(s).",
                    char_name, last_pos, tolerance, attempt,
                )
                return
            self.logger.warning(
                "Parking: '%s' não chegou (pos=%s) na tentativa %d/%d.",
                char_name, last_pos, attempt, max_attempts,
            )

        raise ParkingNotReachedError(
            f"'{char_name}' não chegou a nenhuma coordenada configurada após "
            f"{max_attempts} tentativa(s) (última pos={last_pos})"
        )

    def _choose_server(self, servers: list[ServerInfo]) -> ServerInfo:
        """Prioridade de servidor: nome > codigo > indice > primeiro visivel.

        O nome configurado pode ser curto ("Sv1") ou completo ("MEGAMU Sv1").
        Cada entrada possui varias strings no objeto base; a tela usa
        principalmente string_30, enquanto display_name pode devolver string_20.
        Por isso comparamos contra todas as strings lidas da memoria.
        """
        preferred_name = self.config.get("selection.server.name")
        preferred_code = self.config.get("selection.server.code")
        preferred_index = self.config.get("selection.server.index")

        # A lista da memoria acumula entradas velhas (visible=False) ao longo da
        # sessao; entre varios matches, o visivel e a entrada fresca da tela.
        def _prefer_visible(matches: list[ServerInfo]) -> ServerInfo | None:
            if not matches:
                return None
            for server in matches:
                if self._server_is_visible(server):
                    return server
            return matches[0]

        if preferred_name:
            lowered = str(preferred_name).lower()
            chosen = _prefer_visible(
                [s for s in servers if self._server_matches_name(s, lowered)]
            )
            if chosen is not None:
                return chosen

        if preferred_code is not None:
            expected = int(preferred_code)
            chosen = _prefer_visible(
                [
                    s for s in servers
                    if expected in s.ints.values() or expected == s.wrapper_int
                ]
            )
            if chosen is not None:
                return chosen

        if preferred_index is not None:
            expected_index = int(preferred_index)
            for server in servers:
                if server.index == expected_index:
                    return server

        if not servers:
            raise RuntimeError("No servers available")
        for server in servers:
            if self._server_is_visible(server):
                return server
        for server in servers:
            if server.available_flag:
                return server
        return servers[0]

    def _server_matches_name(self, server: ServerInfo, preferred_lower: str) -> bool:
        """Compara o nome preferido com todos os textos conhecidos do servidor."""
        preferred = self._normalize_server_name(preferred_lower)
        if not preferred:
            return False

        candidates = self._server_name_candidates(server)
        normalized_candidates = [
            self._normalize_server_name(value)
            for value in candidates
            if value
        ]

        # Passo 1: igualdade exata. Resolve "MEGAMU Sv1" contra string_30 e
        # evita que "Sv1" case por acidente com "Sv11".
        if preferred in normalized_candidates:
            return True

        preferred_tokens = set(preferred.split())
        for candidate in normalized_candidates:
            candidate_tokens = set(candidate.split())
            if preferred in candidate_tokens:
                return True
            if candidate in preferred_tokens:
                return True
            if " " in preferred and preferred in candidate:
                return True
        return False

    @staticmethod
    def _server_name_candidates(server: ServerInfo) -> list[str]:
        """Lista todos os nomes/textos que podem representar o mesmo servidor."""
        values: list[str] = [server.display_name]
        for value in server.strings.values():
            if value:
                values.append(value)
        return values

    @staticmethod
    def _normalize_server_name(value: str) -> str:
        """Remove tags Unity rich text e normaliza espacos para comparar nomes."""
        no_tags = re.sub(r"<[^>]+>", " ", str(value).lower())
        normalized = re.sub(r"[^a-z0-9]+", " ", no_tags)
        return " ".join(normalized.split())

    def _ensure_remember_state(self, state: GameStateReader, desired: bool) -> None:
        """Deixa o checkbox 'Lembrar de mim' no estado desejado.

        Le o estado REAL do Toggle (Toggle.m_IsOn) e so clica se estiver diferente
        do desejado, re-verificando depois. Assim, se ja vier desmarcado, nao mexe;
        se vier marcado e o desejado for desmarcado, clica para desmarcar.
        """
        remember_point = self.config.get("input.login_form.remember")
        if not remember_point:
            self.logger.warning(
                "Sem ponto de clique do 'Lembrar de mim' (input.login_form.remember); pulando."
            )
            return

        for attempt in range(1, 4):
            _toggle, is_on = state.read_remember_toggle()
            if is_on is None:
                self.logger.warning("Nao consegui ler o checkbox 'Lembrar de mim'; pulando ajuste.")
                return
            self.logger.info(
                "Lembrar de mim: atual=%s desejado=%s (tentativa %s/3)", is_on, desired, attempt
            )
            if is_on == desired:
                return
            self._input().click_design(remember_point, "remember")
            time.sleep(0.3)

        self.logger.warning(
            "Nao consegui deixar 'Lembrar de mim' como %s apos 3 tentativas.", desired
        )

    # Glifos confundiveis na fonte do jogo: l/I/1/|/!/i sao quase identicos, idem
    # O/0. O nome no jogo (ex.: 'ClVIC', 'ScofieId') costuma divergir do cadastrado
    # no site so por esses caracteres -> o match exato falha. Normalizamos para um
    # match tolerante (fallback), sem afetar o match exato.
    _NAME_CONFUSABLES = str.maketrans(
        {"l": "i", "1": "i", "|": "i", "!": "i", "0": "o"}
    )

    @classmethod
    def _normalize_char_name(cls, value: str) -> str:
        return "".join(str(value or "").split()).lower().translate(cls._NAME_CONFUSABLES)

    def _choose_character(self, characters: list[CharacterInfo]) -> CharacterInfo:
        """Prioridade de personagem: nome (exato > tolerante a glifos) > slot > indice > primeiro."""
        preferred_name = self.config.get("selection.character.name")
        preferred_slot = self.config.get("selection.character.slot")
        preferred_index = int(self.config.get("selection.character.index", 0) or 0)

        if preferred_name:
            lowered = str(preferred_name).lower()
            for character in characters:
                if character.name and character.name.lower() == lowered:
                    return character
            # Fallback tolerante a glifos confundiveis (l/I/1, O/0). So aceita se
            # houver exatamente UM candidato (evita escolher o errado por ambiguidade).
            target = self._normalize_char_name(preferred_name)
            fuzzy = [c for c in characters if c.name and self._normalize_char_name(c.name) == target]
            if len(fuzzy) == 1:
                self.logger.info(
                    "Personagem casado por nome tolerante a glifos: cadastrado=%r jogo=%r",
                    preferred_name, fuzzy[0].name,
                )
                return fuzzy[0]

        if preferred_slot is not None:
            expected = int(preferred_slot)
            for character in characters:
                if character.slot == expected:
                    return character

        for character in characters:
            if character.index == preferred_index:
                return character

        if not characters:
            raise RuntimeError("No characters available")
        return characters[0]

    def _log_server(self, server: ServerInfo) -> None:
        self.logger.info(
            "Server[%s] name=%r visible=%s flags=(%s,%s) wrapper_int=%s ints=%s strings=%s entry=0x%X server=0x%X",
            server.index,
            server.display_name,
            self._server_is_visible(server),
            server.available_flag,
            server.locked_flag,
            server.wrapper_int,
            server.ints,
            server.strings,
            server.entry_address,
            server.server_address,
        )

    def _log_lobby_ui_status(self, lobby: LobbyUiStatus) -> None:
        """Loga a UI do lobby sem depender de clique remoto."""
        entries = [
            {
                "index": entry.index,
                "wrapper": f"0x{entry.wrapper_address:X}",
                "character": f"0x{entry.character_address:X}",
                "game_object": f"0x{entry.game_object:X}",
            }
            for entry in lobby.character_ui_entries
        ]
        self.logger.info(
            "LobbyUI lobby=0x%X entry_button=0x%X selected_index=%s ui_array=0x%X ui_entries=%s",
            lobby.lobby_ui,
            lobby.character_entry_button,
            lobby.selected_index,
            lobby.character_ui_array,
            entries,
        )

    def _log_character(self, character: CharacterInfo) -> None:
        self.logger.info(
            "Character[%s] slot=%s name=%r level=%s class=%s change_up=%s addr=0x%X",
            character.index,
            character.slot,
            character.name,
            character.level,
            character.class_code,
            character.change_up,
            character.address,
        )

    def _input(self) -> InputController:
        if not self.input:
            raise RuntimeError("InputController is not initialized")
        return self.input

    def _human(self) -> "Humanizer":
        """Humanizer compartilhado (mesma instancia do InputController)."""
        return self._input().human

    def _bbox_to_design_hitbox(self, bbox: tuple[int, int, int, int]) -> list[float] | None:
        """Converte a bbox (coords de cliente) do botao detectado visualmente em
        meia-extensao [hx, hy] em design px — o sorteio usa a area REAL do botao."""
        try:
            client_w, client_h = self.window_controller.refresh_client_size()
            if client_w <= 0 or client_h <= 0:
                return None
            design_w = float(self.config.get("input.design_width", 1280) or 1280)
            design_h = float(self.config.get("input.design_height", 720) or 720)
            half_w = (float(bbox[2]) - float(bbox[0])) / 2.0 * design_w / client_w
            half_h = (float(bbox[3]) - float(bbox[1])) / 2.0 * design_h / client_h
            return [max(0.0, half_w), max(0.0, half_h)]
        except Exception:  # noqa: BLE001 — sem bbox, cai na hitbox da config
            return None

    def _visual(self) -> VisualFallbackDetector:
        if not self.visual:
            self.visual = VisualFallbackDetector(self.config, self.logger, self.window_controller)
        return self.visual
