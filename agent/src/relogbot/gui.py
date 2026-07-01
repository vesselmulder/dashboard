from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any

import customtkinter as ctk

from . import credentials, discovery, megamu_config, secure_store
from .api_client import ApiClient, ApiError
from .config_manager import (
    MAPS, DEFAULT_CONFIG, _deep_merge, map_name,
    MOVE_DESTINATIONS, move_base_labels, tokens_for_base, move_destination_for_token,
)

# Interface nativa do agente Dashboard (customtkinter, tema dark).
#
# Fluxo: ao abrir, a GUI descobre a URL do backend sozinha (discovery.py) e tenta
# restaurar a sessao salva (DPAPI). Se nao houver sessao valida, mostra a TELA DE
# LOGIN (apelido + codigo). So apos autenticar libera as 4 abas:
#   1. Jogo & Conexao        - caminho do .exe + config.ini + relog offline.
#   2. Cadastro de Contas    - contas vindas do backend (com status); o usuario so
#                              preenche a SENHA de cada uma (individual ou em massa).
#   3. Configuracoes         - automacao + calibracao (Modo desenvolvedor).
#   4. Logs & Controle       - rodar agente/inspecionar e ver a saida ao vivo.
# Barra de status fixa no topo (backend/agente/sync + Iniciar/Parar + Sair).
#
# DOIS FLUXOS SEPARADOS (nao confundir):
#   - Senhas das contas: guardadas SO localmente (DPAPI). A senha nunca vai ao
#     backend; o relog a digita dentro do jogo.
#   - Sync do config.ini: automatico, feito pelo orquestrador (POST /agent/config),
#     envia login + chaves (sem senha). A GUI so EXIBE o status dessa sync.
#
# A GUI salva config.json e roda o modulo src.relogbot em subprocesso (que restaura
# a mesma sessao via DPAPI).

# Quando empacotado (PyInstaller), __file__ aponta para a pasta temporaria de
# extracao; o config.json e o cwd do subprocesso ficam ao lado do .exe.
if getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(sys.executable).resolve().parent
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config.json"

# Paleta (dark mode) — ver docs/plano da GUI.
COLORS = {
    "primary": "#3B82F6",
    "primary_hover": "#2563EB",
    "success": "#10B981",
    "error": "#EF4444",
    "warning": "#F59E0B",
    "bg": "#0F172A",
    "bg2": "#1E293B",
    "bg3": "#334155",
    "hover": "#475569",
    "text": "#F1F5F9",
    "muted": "#94A3B8",
}


def _read_config() -> dict[str, Any]:
    if CONFIG_PATH.exists():
        try:
            with CONFIG_PATH.open("r", encoding="utf-8") as handle:
                return _deep_merge(DEFAULT_CONFIG, json.load(handle))
        except Exception as exc:
            # config.json corrompido nao pode impedir o app (windowed, sem console)
            # de abrir: preserva o arquivo para inspecao e segue com os padroes.
            try:
                bad = CONFIG_PATH.with_suffix(".json.bad")
                CONFIG_PATH.replace(bad)
                messagebox.showwarning(
                    "Configuração inválida",
                    f"O {CONFIG_PATH.name} está inválido ({exc}).\n"
                    f"Ele foi renomeado para {bad.name} e os padrões foram restaurados.",
                )
            except Exception:
                pass
    return json.loads(json.dumps(DEFAULT_CONFIG))


def _write_config(data: dict[str, Any]) -> None:
    with CONFIG_PATH.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def _get(data: dict[str, Any], path: str, default: Any = None) -> Any:
    node: Any = data
    for part in path.split("."):
        if not isinstance(node, dict):
            return default
        node = node.get(part)
    return default if node is None else node


def _set(data: dict[str, Any], path: str, value: Any) -> None:
    node = data
    parts = path.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def _none_if_blank(value: str) -> str | None:
    value = value.strip()
    return value or None


def _int_or_none(value: str) -> int | None:
    value = value.strip()
    if not value:
        return None
    return int(value)


def _float_or_none(value: str) -> float | None:
    value = value.strip().replace(",", ".")  # aceita "3,5" (teclado pt-BR)
    if not value:
        return None
    return float(value)


class Collapsible(ctk.CTkFrame):
    """Secao com cabecalho clicavel que mostra/esconde o conteudo (acordeao)."""

    def __init__(self, master: Any, title: str, opened: bool = False) -> None:
        super().__init__(master, fg_color=COLORS["bg2"], corner_radius=8)
        self.columnconfigure(0, weight=1)
        self._title = title
        self._opened = opened
        self.header = ctk.CTkButton(
            self,
            text=self._label(),
            anchor="w",
            height=38,
            fg_color=COLORS["bg3"],
            hover_color=COLORS["hover"],
            text_color=COLORS["text"],
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self.toggle,
        )
        self.header.grid(row=0, column=0, sticky="ew")
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.columnconfigure(1, weight=1)
        if opened:
            self.body.grid(row=1, column=0, sticky="ew", padx=12, pady=(6, 10))

    def _label(self) -> str:
        return f"{'▼' if self._opened else '▶'}   {self._title}"

    def toggle(self) -> None:
        self._opened = not self._opened
        self.header.configure(text=self._label())
        if self._opened:
            self.body.grid(row=1, column=0, sticky="ew", padx=12, pady=(6, 10))
        else:
            self.body.grid_remove()


class RelogBotGui(ctk.CTk):
    """Janela principal do agente (customtkinter, dark)."""

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Dashboard")
        # Janela compacta e TRAVADA: a barra de status foi enxugada para caber aqui
        # sem precisar redimensionar (ver _build_status_bar). resizable(False, False)
        # impede maximizar/diminuir.
        self.geometry("900x720")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg"])

        # Mesmo icone do .exe (o que aparece na pasta) tambem na barra de tarefas.
        self._icon_path = self._resolve_icon_path()
        self._apply_window_icon()
        # customtkinter reaplica o proprio icone pouco depois do init; reforca o nosso.
        self.after(300, self._apply_window_icon)

        self.config_data = _read_config()
        # Modo memória é o ÚNICO suportado pela GUI. Configs antigas podem ter sido
        # salvas com o modo clique (enabled=False); força memória e persiste uma vez,
        # para o orquestrador (subprocesso, lê o config.json) também rodar em memória
        # mesmo que o usuário nunca abra as Configurações.
        if not bool(_get(self.config_data, "input.memory_ui.enabled", False)):
            _set(self.config_data, "input.memory_ui.enabled", True)
            try:
                _write_config(self.config_data)
            except Exception:
                pass
        self.output_queue: queue.Queue[str] = queue.Queue()
        self.process: subprocess.Popen[str] | None = None
        self._current_command: str | None = None
        # True enquanto o worker de start_bot prepara/lanca o subprocesso (evita
        # dois Iniciar simultaneos no intervalo em que self.process ainda e None).
        self._starting = False

        self.vars: dict[str, tk.Variable] = {}
        # Cada comando de chat: enabled (BooleanVar), text (StringVar), status
        # (lista de status_geral em que o comando vale; vazia = todos) e a label
        # do botao de status. Ver _build_chat_commands.
        self.chat_cmd_rows: list[dict] = []
        self._available_statuses: list[str] = []
        self.dev_mode = tk.BooleanVar(value=bool(_get(self.config_data, "debug", False)))

        # Estado exibido na barra de status.
        self.backend_state = "off"  # off | ok | err
        self.agent_running = False
        # Observabilidade do subprocesso: heartbeat/congelamento, auto-restart e
        # sessao perdida. _last_agent_signal = monotonic do ultimo sinal de vida.
        self._agent_frozen = False
        self._last_agent_signal = 0.0
        self._user_stopped = False       # True quando o usuario clicou Parar (nao auto-reiniciar)
        self._session_lost = False
        self._restart_count = 0
        self._restart_window_start = 0.0
        self._tray = None

        # Sessao/conexao com o backend (autenticada na GUI; URL descoberta sozinha).
        self.api: ApiClient | None = None
        self.api_url: str = ""
        self.user_name: str = ""
        self._main_built = False

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Fila para rodar callbacks vindos de threads na main thread (tkinter nao e
        # thread-safe; nao chamamos widgets direto de threads de rede).
        self._ui_queue: queue.Queue = queue.Queue()
        self.after(50, self._drain_ui)

        # Tela inicial: "conectando" enquanto resolve a URL e tenta restaurar a sessao.
        self._build_splash()
        threading.Thread(target=self._boot, daemon=True).start()

    def _run_on_ui(self, fn) -> None:
        """Agenda fn para rodar na main thread (chamado de threads de rede)."""
        self._ui_queue.put(fn)

    def _drain_ui(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                pass
        self.after(50, self._drain_ui)

    # ── boot: descobre URL + tenta restaurar sessao ─────────────────────────────
    def _build_splash(self) -> None:
        self._splash = ctk.CTkFrame(self, fg_color=COLORS["bg"])
        self._splash.grid(row=0, column=0, sticky="nsew")
        self._splash.columnconfigure(0, weight=1)
        self._splash.rowconfigure(0, weight=1)
        ctk.CTkLabel(
            self._splash, text="Dashboard\n\nConectando ao servidor...",
            font=ctk.CTkFont(size=18, weight="bold"), text_color=COLORS["text"], justify="center",
        ).grid(row=0, column=0)

    def _boot(self) -> None:
        self.api_url = discovery.resolve_api_url(self.config_data.get("backend", {}).get("api_url", ""))
        # Tenta restaurar a sessao salva (refresh token via DPAPI).
        try:
            session = secure_store.load_session()
        except Exception:
            session = None
        # A URL salva e ignorada de proposito: dominio proprio e Railway sao o
        # mesmo backend e o token vale nos dois. Tentamos contra a URL resolvida.
        if session and session.get("refresh_token"):
            name = session["name"]
            client = ApiClient(
                self.api_url, name=name, refresh_token=session["refresh_token"],
                on_token_update=lambda tok: secure_store.save_session(self.api_url, name, tok),
            )
            try:
                if client.login():
                    self.api = client
                    self.user_name = name
                    self._run_on_ui(self._show_main)
                    return
            except ApiError:
                pass
            # Falha de refresh (token revogado/expirado ou rede): NAO apaga a
            # sessao salva — evita re-login permanente por erro transitorio.
        self._run_on_ui(self._show_login)

    # ── tela de login (gate) ─────────────────────────────────────────────────────
    def _show_login(self) -> None:
        if getattr(self, "_splash", None) is not None:
            self._splash.destroy()
            self._splash = None
        if getattr(self, "_login_frame", None) is not None:
            self._login_frame.destroy()

        self._login_frame = ctk.CTkFrame(self, fg_color=COLORS["bg"])
        self._login_frame.grid(row=0, column=0, sticky="nsew")
        self._login_frame.columnconfigure(0, weight=1)
        self._login_frame.rowconfigure(0, weight=1)

        card = ctk.CTkFrame(self._login_frame, fg_color=COLORS["bg2"], corner_radius=12)
        card.grid(row=0, column=0)
        card.columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card, text="Dashboard", font=ctk.CTkFont(size=22, weight="bold"),
            text_color=COLORS["text"],
        ).grid(row=0, column=0, padx=40, pady=(28, 4))
        ctk.CTkLabel(
            card, text="Entre com seu apelido e código de acesso.",
            text_color=COLORS["muted"],
        ).grid(row=1, column=0, padx=40, pady=(0, 16))

        self._login_name = tk.StringVar()
        self._login_code = tk.StringVar()
        name_entry = ctk.CTkEntry(card, textvariable=self._login_name, placeholder_text="apelido", width=280)
        name_entry.grid(row=2, column=0, padx=40, pady=6)
        code_entry = ctk.CTkEntry(card, textvariable=self._login_code, placeholder_text="código", show="•", width=280)
        code_entry.grid(row=3, column=0, padx=40, pady=6)
        code_entry.bind("<Return>", lambda _e: self._attempt_login())

        self._login_error = ctk.CTkLabel(card, text="", text_color=COLORS["error"], wraplength=280)
        self._login_error.grid(row=4, column=0, padx=40, pady=(4, 0))

        self._login_btn = ctk.CTkButton(
            card, text="Entrar", width=280, fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"], command=self._attempt_login,
        )
        self._login_btn.grid(row=5, column=0, padx=40, pady=(10, 28))
        name_entry.focus_set()

    def _attempt_login(self) -> None:
        name = self._login_name.get().strip()
        code = self._login_code.get().strip()
        if not name or not code:
            self._login_error.configure(text="Preencha apelido e código.")
            return
        self._login_btn.configure(state="disabled", text="Entrando...")
        self._login_error.configure(text="")
        threading.Thread(target=self._do_login, args=(name, code), daemon=True).start()

    def _do_login(self, name: str, code: str) -> None:
        client = ApiClient(
            self.api_url, name=name, code=code,
            on_token_update=lambda tok: secure_store.save_session(self.api_url, name, tok),
        )
        try:
            client.login()
        except ApiError as exc:
            self._run_on_ui(lambda: self._login_failed(str(exc)))
            return
        self.api = client
        self.user_name = name
        # Cunha uma SEGUNDA sessao, independente, para o orquestrador (subprocesso):
        # cada um tem sua RefreshSession, entao o refresh rotativo de um nao revoga
        # o token do outro (era o que forcava re-login a cada abertura).
        self._mint_orchestrator_session(name, code)
        self._run_on_ui(self._show_main)

    def _mint_orchestrator_session(self, name: str, code: str) -> None:
        """Cria a sessao do slot do orquestrador com o mesmo apelido+codigo."""
        try:
            orch = ApiClient(self.api_url, name=name, code=code)
            orch.login()
            if orch.refresh_token:
                secure_store.save_session(
                    self.api_url, name, orch.refresh_token,
                    slot=secure_store.SLOT_ORCHESTRATOR,
                )
        except ApiError:
            # Melhor esforco: se falhar, o orquestrador cai no fallback de config.
            pass

    def _ensure_orchestrator_session(self) -> None:
        """Garante que o slot do orquestrador tem uma sessao valida antes de Iniciar.

        No login fresco isso ja foi feito por _mint_orchestrator_session (com o
        codigo). Mas quando o app reabre com a sessao restaurada (sem digitar o
        codigo), o slot do orquestrador pode nao existir. Aqui validamos/recriamos
        a sessao a partir da sessao viva da GUI (self.api), via /auth/spawn-session.
        """
        # 1) Se ja existe e ainda refresha, mantem (o token rotacionado e re-salvo).
        try:
            session = secure_store.load_session(slot=secure_store.SLOT_ORCHESTRATOR)
        except Exception:
            session = None
        if session and session.get("refresh_token"):
            name = session["name"]
            client = ApiClient(
                self.api_url, name=name, refresh_token=session["refresh_token"],
                on_token_update=lambda tok: secure_store.save_session(
                    self.api_url, name, tok, slot=secure_store.SLOT_ORCHESTRATOR,
                ),
            )
            try:
                if client.login():
                    return
            except ApiError:
                pass
        # 2) Ausente ou invalida: cunha uma nova sessao a partir da sessao viva da GUI.
        if not self.api:
            return
        try:
            refresh_token = self.api.spawn_session()
            secure_store.save_session(
                self.api_url, self.user_name, refresh_token,
                slot=secure_store.SLOT_ORCHESTRATOR,
            )
        except ApiError:
            # Melhor esforco: se falhar, o orquestrador cai no fallback de config.
            pass

    def _login_failed(self, message: str) -> None:
        self._login_error.configure(text=message)
        self._login_btn.configure(state="normal", text="Entrar")

    def _logout(self) -> None:
        if self.process and self.process.poll() is None:
            if not messagebox.askyesno("Sair", "O agente está em execução. Parar e sair da conta?"):
                return
            try:
                self.process.terminate()
            except Exception:
                pass
        try:
            if self.api:
                self.api.logout()
        except Exception:
            pass
        try:
            secure_store.delete_all_sessions()
        except Exception:
            pass
        self.api = None
        self.agent_running = False
        for child in self.winfo_children():
            child.destroy()
        self._main_built = False
        self._show_login()

    # ── UI principal (apos autenticar) ──────────────────────────────────────────
    def _show_main(self) -> None:
        for attr in ("_splash", "_login_frame"):
            frame = getattr(self, attr, None)
            if frame is not None:
                frame.destroy()
                setattr(self, attr, None)
        if self._main_built:
            return
        self._main_built = True

        # NAO pinar a URL resolvida no config: o orquestrador (subprocesso) faz a
        # propria descoberta, e um valor fixo aqui viraria override permanente,
        # desativando o fallback Railway. Migracao: versoes antigas pinavam a URL —
        # limpa o pin se ele for uma das URLs embutidas (override real e preservado).
        pinned = str(_get(self.config_data, "backend.api_url", "") or "").strip().rstrip("/")
        if pinned in {discovery.PRIMARY_API_URL, discovery.FALLBACK_API_URL}:
            _set(self.config_data, "backend.api_url", "")

        self._build_status_bar()
        self._build_tabs()
        self._load_vars()
        self._refresh_accounts()
        self._refresh_status_bar()
        self.after(100, self._drain_output)
        self._init_tray()

    # ── barra de status (fixa no topo) ───────────────────────────────────────────
    def _build_status_bar(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=0)
        self.rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(self, fg_color=COLORS["bg2"], corner_radius=0, height=64)
        bar.grid(row=0, column=0, sticky="ew")
        bar.grid_propagate(False)
        # Barra enxuta (sem título "Dashboard" nem o Sync — este foi p/ a aba Jogo &
        # Conexão): mantém a janela compacta. Spacer de peso empurra os controles à
        # direita. O lbl_sync é criado na aba de conexão (ver _build_login_tab).
        bar.columnconfigure(2, weight=1)

        self.lbl_backend = ctk.CTkLabel(bar, text="● Backend: —", text_color=COLORS["muted"])
        self.lbl_backend.grid(row=0, column=0, padx=(16, 10), pady=14)
        self.lbl_agent = ctk.CTkLabel(bar, text="● Agente: parado", text_color=COLORS["muted"])
        self.lbl_agent.grid(row=0, column=1, padx=10)

        self.btn_start = ctk.CTkButton(
            bar, text="▶ Iniciar", width=110, fg_color=COLORS["success"],
            hover_color="#0E9F6E", command=lambda: self.start_bot("agent"),
        )
        self.btn_start.grid(row=0, column=3, padx=(10, 6), pady=12)
        self.btn_stop = ctk.CTkButton(
            bar, text="■ Parar", width=80, fg_color=COLORS["error"],
            hover_color="#DC2626", command=self.stop_bot,
        )
        self.btn_stop.grid(row=0, column=4, padx=(0, 8), pady=12)

        ctk.CTkLabel(
            bar, text=f"👤 {self.user_name}", text_color=COLORS["muted"],
        ).grid(row=0, column=5, padx=(6, 6))
        ctk.CTkButton(
            bar, text="Sair", width=64, fg_color=COLORS["bg3"], hover_color=COLORS["hover"],
            command=self._logout,
        ).grid(row=0, column=6, padx=(0, 16), pady=12)

    def _refresh_status_bar(self) -> None:
        if self._session_lost:
            self.lbl_backend.configure(
                text="● Backend: sessão perdida", text_color=COLORS["error"]
            )
        else:
            backend = {
                "ok": ("● Backend: conectado", COLORS["success"]),
                "err": ("● Backend: erro", COLORS["error"]),
                "off": ("● Backend: —", COLORS["muted"]),
            }[self.backend_state]
            self.lbl_backend.configure(text=backend[0], text_color=backend[1])

        if self.agent_running and self._agent_frozen:
            self.lbl_agent.configure(
                text="● Agente: sem resposta?", text_color=COLORS["warning"]
            )
        elif self.agent_running:
            self.lbl_agent.configure(text="● Agente: rodando", text_color=COLORS["success"])
        else:
            self.lbl_agent.configure(text="● Agente: parado", text_color=COLORS["muted"])

        if self._tray is not None:
            self._tray.update(self.agent_running)

    # ── abas ─────────────────────────────────────────────────────────────────────
    def _build_tabs(self) -> None:
        self.tabs = ctk.CTkTabview(
            self, fg_color=COLORS["bg"], segmented_button_fg_color=COLORS["bg2"],
            segmented_button_selected_color=COLORS["primary"],
            segmented_button_selected_hover_color=COLORS["primary_hover"],
        )
        self.tabs.grid(row=1, column=0, sticky="nsew", padx=12, pady=12)

        tab_login = self.tabs.add("Jogo & Conexão")
        tab_accounts = self.tabs.add("Cadastro de Contas")
        tab_settings = self.tabs.add("Configurações")
        tab_logs = self.tabs.add("Logs & Controle")

        for tab in (tab_login, tab_accounts, tab_settings, tab_logs):
            tab.columnconfigure(0, weight=1)
            tab.rowconfigure(0, weight=1)

        self._build_login_tab(tab_login)
        self._build_accounts_tab(tab_accounts)
        self._build_settings_tab(tab_settings)
        self._build_logs_tab(tab_logs)

    # ── aba 1: Login & Backend ───────────────────────────────────────────────────
    def _build_login_tab(self, parent: ctk.CTkFrame) -> None:
        scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        scroll.grid(row=0, column=0, sticky="nsew")
        scroll.columnconfigure(1, weight=1)
        row = 0

        ctk.CTkLabel(
            scroll, text=f"Conectado a {self.api_url}", text_color=COLORS["muted"],
        ).grid(row=row, column=0, columnspan=3, sticky="w", pady=(0, 6))
        row += 1

        row = self._section(scroll, row, "Jogo")
        row = self._entry(
            scroll, row, "Executável do jogo (.exe)", "game.executable_path",
            "Caminho do arquivo que abre o jogo. Ex.: C:\\Games\\MEGAMU\\MEGAMU.exe", browse=True,
        )
        row = self._entry(
            scroll, row, "Arquivo config.ini do launcher (opcional)", "backend.config_ini_path",
            "Deixe vazio para autodetectar. É lido e enviado ao backend automaticamente (login + chaves).",
            browse_file=True,
        )
        detect = ctk.CTkFrame(scroll, fg_color="transparent")
        detect.grid(row=row, column=1, sticky="w", pady=(0, 10))
        ctk.CTkButton(
            detect, text="Detectar launcher", width=150, fg_color=COLORS["bg3"],
            hover_color=COLORS["hover"], command=self._detect_launcher,
        ).grid(row=0, column=0, padx=(0, 8))
        self._launcher_status = tk.StringVar(value="")
        ctk.CTkLabel(detect, textvariable=self._launcher_status, text_color=COLORS["muted"]).grid(
            row=0, column=1, padx=(0, 16)
        )
        ctk.CTkButton(
            detect, text="Detectar config.ini", width=160, fg_color=COLORS["bg3"],
            hover_color=COLORS["hover"], command=self._detect_config_ini,
        ).grid(row=0, column=2)
        self._config_ini_status = tk.StringVar(value="")
        ctk.CTkLabel(detect, textvariable=self._config_ini_status, text_color=COLORS["muted"]).grid(
            row=0, column=3, padx=(12, 0)
        )
        row += 1

        # Status da última sincronização do config.ini com o backend (mora aqui, ao
        # lado do config.ini; atualizado por _scan_status_line quando o agente roda).
        self.lbl_sync = ctk.CTkLabel(
            scroll, text="Sync config.ini: nunca", text_color=COLORS["muted"],
        )
        self.lbl_sync.grid(row=row, column=1, sticky="w", pady=(0, 4))
        row += 1

    # ── aba 2: Cadastro de Contas (contas do backend + senhas DPAPI) ─────────────
    def _build_accounts_tab(self, parent: ctk.CTkFrame) -> None:
        parent.rowconfigure(4, weight=1)
        self._account_pwd_vars: dict[str, tk.StringVar] = {}
        # Última resposta do backend guardada para re-renderizar com busca/filtro
        # sem precisar consultar a rede de novo.
        self._last_backend_rows: list[dict] = []
        self._last_saved: set[str] = set()
        self._last_error: str | None = None

        ctk.CTkLabel(
            parent,
            text=(
                "As contas vêm do servidor (as que têm status e devem ser relogadas) na MESMA ordem do "
                "site: Farm, Up, Santa (por grupo) e Outros. Você só preenche a SENHA de cada uma. As "
                "senhas ficam SÓ neste computador, cifradas pelo Windows (DPAPI) — nunca vão ao backend; "
                "o agente as digita no login do jogo."
            ),
            text_color=COLORS["muted"], wraplength=920, justify="left",
        ).grid(row=0, column=0, sticky="w", padx=4, pady=(2, 8))

        toolbar = ctk.CTkFrame(parent, fg_color="transparent")
        toolbar.grid(row=1, column=0, sticky="ew", padx=4)
        ctk.CTkButton(
            toolbar, text="↻ Atualizar lista", width=150, fg_color=COLORS["bg3"],
            hover_color=COLORS["hover"], command=self._refresh_accounts,
        ).grid(row=0, column=0, padx=(0, 8))
        ctk.CTkButton(
            toolbar, text="Salvar todas as senhas", width=180, fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"], command=self._save_all_passwords,
        ).grid(row=0, column=1, padx=(0, 8))
        ctk.CTkButton(
            toolbar, text="+ Conta manual", width=130, fg_color=COLORS["bg3"],
            hover_color=COLORS["hover"], command=self._add_manual_account,
        ).grid(row=0, column=2)
        self.acc_status = ctk.CTkLabel(toolbar, text="", text_color=COLORS["muted"])
        self.acc_status.grid(row=0, column=3, padx=(12, 0))

        # Senha padrão para TODAS as contas. Cada conta ainda pode ser alterada
        # individualmente no cartão dela (campo "nova senha" + "Salvar").
        self.default_pwd_var = tk.StringVar()
        ctk.CTkLabel(toolbar, text="Senha padrão:", text_color=COLORS["text"]).grid(
            row=1, column=0, sticky="w", pady=(8, 0)
        )
        ctk.CTkEntry(
            toolbar, textvariable=self.default_pwd_var, show="•", width=180,
            placeholder_text="senha para todas as contas",
        ).grid(row=1, column=1, sticky="w", pady=(8, 0))
        ctk.CTkButton(
            toolbar, text="Aplicar a todas", width=140, fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"], command=self._apply_default_password,
        ).grid(row=1, column=2, sticky="w", padx=(8, 0), pady=(8, 0))

        # Busca (login/nick) + filtros (categoria de farm e grupo santa). Só
        # afetam o que aparece; não tocam nos dados nem consultam a rede.
        filters = ctk.CTkFrame(parent, fg_color="transparent")
        filters.grid(row=2, column=0, sticky="ew", padx=4, pady=(8, 0))
        ctk.CTkLabel(filters, text="Buscar:", text_color=COLORS["text"]).grid(
            row=0, column=0, sticky="w", padx=(0, 4)
        )
        self.acc_search_var = tk.StringVar()
        self.acc_search_var.trace_add("write", lambda *_: self._apply_account_filters())
        ctk.CTkEntry(
            filters, textvariable=self.acc_search_var, width=220,
            placeholder_text="login ou nick…",
        ).grid(row=0, column=1, sticky="w", padx=(0, 16))
        ctk.CTkLabel(filters, text="Categoria:", text_color=COLORS["text"]).grid(
            row=0, column=2, sticky="w", padx=(0, 4)
        )
        self.acc_cat_var = tk.StringVar(value="Todas")
        ctk.CTkOptionMenu(
            filters, variable=self.acc_cat_var, width=130,
            values=["Todas", "Farm", "Up", "Santa", "Outros", "Locais"],
            fg_color=COLORS["bg3"], button_color=COLORS["bg3"], button_hover_color=COLORS["hover"],
            command=lambda *_: self._apply_account_filters(),
        ).grid(row=0, column=3, sticky="w", padx=(0, 16))
        ctk.CTkLabel(filters, text="Grupo santa:", text_color=COLORS["text"]).grid(
            row=0, column=4, sticky="w", padx=(0, 4)
        )
        self.acc_group_var = tk.StringVar(value="Todos")
        self.acc_group_menu = ctk.CTkOptionMenu(
            filters, variable=self.acc_group_var, width=130, values=["Todos"],
            fg_color=COLORS["bg3"], button_color=COLORS["bg3"], button_hover_color=COLORS["hover"],
            command=lambda *_: self._apply_account_filters(),
        )
        self.acc_group_menu.grid(row=0, column=5, sticky="w")

        # ── Party (PT): toggle MESTRE (ativar todas). Os toggles por GRUPO SANTA
        # ficam no cabeçalho de cada grupo dentro da lista (ver _render_account_header).
        party = ctk.CTkFrame(parent, fg_color="transparent")
        party.grid(row=3, column=0, sticky="ew", padx=4, pady=(8, 0))
        self.party_enabled_var = tk.BooleanVar(
            value=bool(_get(self.config_data, "automation.party_enabled", False))
        )
        ctk.CTkSwitch(
            party, text="Dar PT ao grupo (ativar todas)", variable=self.party_enabled_var,
            progress_color=COLORS["primary"], text_color=COLORS["text"],
            command=self._save_party_enabled,
        ).grid(row=0, column=0, sticky="w", padx=(2, 14), pady=(2, 2))
        ctk.CTkLabel(
            party, text="(o toggle de cada grupo fica no cabeçalho do grupo, abaixo)",
            text_color=COLORS["muted"],
        ).grid(row=0, column=1, sticky="w", padx=(0, 6))
        # Vars e widgets dos toggles por grupo: (re)preenchidos a cada render da lista.
        self._party_group_vars: dict[int, tk.BooleanVar] = {}
        self._party_group_switches: dict[int, ctk.CTkSwitch] = {}

        self.accounts_scroll = ctk.CTkScrollableFrame(
            parent, fg_color=COLORS["bg2"], label_text="Contas", label_fg_color=COLORS["bg3"],
        )
        self.accounts_scroll.grid(row=4, column=0, sticky="nsew", padx=4, pady=(8, 4))
        self.accounts_scroll.columnconfigure(0, weight=1)

    def _save_party_enabled(self) -> None:
        """Salva o toggle MESTRE de PT e propaga para os toggles por grupo: LIGAR ativa
        TODOS os grupos (limpa party_groups_off); DESLIGAR desativa todos e TRAVA os toggles
        por grupo (ficam OFF e não-clicáveis até religar o mestre)."""
        master_on = bool(self.party_enabled_var.get())
        try:
            _set(self.config_data, "automation.party_enabled", master_on)
            if master_on:
                # "Ativar todas": nenhum grupo desligado.
                _set(self.config_data, "automation.party_groups_off", [])
            _write_config(self.config_data)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Erro ao salvar", str(exc))
            return
        # Reflete nos toggles por grupo já desenhados (sem re-buscar do servidor).
        for n, sw in getattr(self, "_party_group_switches", {}).items():
            var = self._party_group_vars.get(n)
            if var is not None:
                var.set(master_on)
            try:
                sw.configure(state="normal" if master_on else "disabled")
            except Exception:  # noqa: BLE001
                pass

    def _party_group_switch(self, parent, n: int):
        """Cria o switch 'Dar PT' de UM grupo santa. ON = participa (mestre ligado E não em
        party_groups_off). Com o mestre DESLIGADO o switch fica OFF e travado (state=disabled).
        Usado no cabeçalho de cada grupo; registra var/widget p/ o mestre e _toggle_party_group."""
        master = bool(_get(self.config_data, "automation.party_enabled", False))
        try:
            off = {int(x) for x in (_get(self.config_data, "automation.party_groups_off", []) or [])}
        except (TypeError, ValueError):
            off = set()
        var = tk.BooleanVar(value=(master and n not in off))
        self._party_group_vars[n] = var
        sw = ctk.CTkSwitch(
            parent, text="Dar PT", variable=var, width=44,
            font=ctk.CTkFont(size=11), progress_color=COLORS["primary"],
            text_color=COLORS["muted"],
            command=lambda gg=n: self._toggle_party_group(gg),
        )
        if not master:
            sw.configure(state="disabled")
        self._party_group_switches[n] = sw
        return sw

    def _toggle_party_group(self, n: int) -> None:
        """Liga/desliga um grupo santa específico (edita automation.party_groups_off)."""
        try:
            off = {int(x) for x in (_get(self.config_data, "automation.party_groups_off", []) or [])}
        except (TypeError, ValueError):
            off = set()
        var = self._party_group_vars.get(n)
        if var is None:
            return
        if var.get():
            off.discard(n)
        else:
            off.add(n)
        try:
            _set(self.config_data, "automation.party_groups_off", sorted(off))
            _write_config(self.config_data)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Erro ao salvar", str(exc))

    def _refresh_accounts(self) -> None:
        if not hasattr(self, "accounts_scroll"):
            return
        self.acc_status.configure(text="Carregando contas do servidor...")
        threading.Thread(target=self._fetch_accounts, daemon=True).start()

    def _fetch_accounts(self) -> None:
        backend_rows: list[dict] = []
        error: str | None = None
        if self.api is not None:
            try:
                live = self.api.get_live()
                backend_rows = live.get("rows", []) if isinstance(live, dict) else []
            except ApiError as exc:
                error = str(exc)
        try:
            saved = set(credentials.list_logins())
        except Exception:
            saved = set()

        def _apply() -> None:
            self._last_backend_rows = backend_rows
            self._last_saved = saved
            self._last_error = error
            self._render_accounts(backend_rows, saved, error)

        self._run_on_ui(_apply)

    def _apply_account_filters(self) -> None:
        """Re-renderiza a lista com a busca/filtros atuais, sem consultar a rede."""
        if not hasattr(self, "accounts_scroll"):
            return
        self._render_accounts(self._last_backend_rows, self._last_saved, self._last_error)

    # Categorias na MESMA ordem do site (DashboardPage.tsx). Contas locais/manuais
    # (sem status do backend) ficam numa seção própria ao final.
    _ACCOUNT_CATEGORY_ORDER = ["farm", "up", "santa", "outros", "locais"]
    _ACCOUNT_CATEGORY_LABEL = {
        "farm": "Farm", "up": "Up", "santa": "Santa",
        "outros": "Outros", "locais": "Locais / manuais",
    }
    _ACCOUNT_FILTER_TO_CATEGORY = {
        "Farm": "farm", "Up": "up", "Santa": "santa", "Outros": "outros", "Locais": "locais",
    }

    @staticmethod
    def _natural_key(value: Any) -> list:
        """Ordenação natural (1, 2, 10) p/ servidor — espelha o numeric:true do site."""
        s = str(value or "").lower()
        return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]

    @staticmethod
    def _santa_group_number(entry: dict) -> int | None:
        g = entry.get("santa_group")
        return g if isinstance(g, int) and not isinstance(g, bool) and g > 0 else None

    def _account_category(self, entry: dict) -> str:
        if not entry["from_backend"]:
            return "locais"
        s = str(entry.get("status_geral") or "").strip().lower()
        if s.startswith("farm - "):
            return "farm"
        if s == "up":
            return "up"
        if s == "santa":
            return "santa"
        return "outros"

    def _account_entries(self, backend_rows: list[dict], saved: set[str]) -> list[dict]:
        entries: list[dict] = []
        seen: set[str] = set()
        for row in backend_rows:
            login = str(row.get("login") or "").strip().lower()
            if not login or login in seen:
                continue
            seen.add(login)
            entries.append({
                "login": login,
                "nome": row.get("nome") or "",
                "status_geral": str(row.get("status_geral") or ""),
                "status": row.get("status_geral") or row.get("telemetry_status") or "",
                "santa_group": row.get("santa_group"),
                "map_name": str(row.get("map_name") or ""),
                "server": str(row.get("server") or ""),
                "from_backend": True,
            })
        for login in sorted(saved):
            if login in seen:
                continue
            entries.append({
                "login": login, "nome": "", "status_geral": "", "status": "(local)",
                "santa_group": None, "map_name": "", "server": "", "from_backend": False,
            })
        return entries

    def _passes_filters(self, entry: dict) -> bool:
        term = self.acc_search_var.get().strip().lower()
        if term and term not in entry["login"].lower() and term not in str(entry["nome"]).lower():
            return False
        cat = self.acc_cat_var.get()
        if cat != "Todas" and self._account_category(entry) != self._ACCOUNT_FILTER_TO_CATEGORY.get(cat):
            return False
        group = self.acc_group_var.get()
        if group != "Todos":
            if self._account_category(entry) != "santa":
                return False
            n = self._santa_group_number(entry)
            if group == "Sem grupo":
                return n is None
            return f"Grupo {n}" == group
        return True

    def _refresh_santa_group_filter(self, entries: list[dict]) -> None:
        """Atualiza as opções do filtro de grupo santa com os grupos existentes."""
        groups = sorted({
            n for e in entries
            if self._account_category(e) == "santa" and (n := self._santa_group_number(e)) is not None
        })
        has_ungrouped = any(
            self._account_category(e) == "santa" and self._santa_group_number(e) is None
            for e in entries
        )
        values = ["Todos"]
        if has_ungrouped:
            values.append("Sem grupo")
        values.extend(f"Grupo {n}" for n in groups)
        self.acc_group_menu.configure(values=values)
        if self.acc_group_var.get() not in values:
            self.acc_group_var.set("Todos")

    def _account_blocks(self, entries: list[dict]) -> list[tuple[int, str, list[dict], int | None]]:
        """Monta os blocos (nível, título, contas) na ordem do site, já ordenados."""
        by_cat: dict[str, list[dict]] = {c: [] for c in self._ACCOUNT_CATEGORY_ORDER}
        for e in entries:
            by_cat[self._account_category(e)].append(e)

        # Cada bloco: (nível, título, contas, grupo_santa|None). O grupo só é
        # preenchido nos sub-blocos "Grupo N" (p/ o toggle "Dar PT" do cabeçalho).
        blocks: list[tuple[int, str, list[dict], int | None]] = []
        for cat in self._ACCOUNT_CATEGORY_ORDER:
            rows = by_cat[cat]
            if not rows:
                continue
            if cat == "farm":
                rows.sort(key=lambda e: (
                    str(e["status_geral"]).lower(), str(e["map_name"]).lower(),
                    self._natural_key(e["server"]),
                ))
            elif cat == "locais":
                rows.sort(key=lambda e: e["login"])
            else:
                rows.sort(key=lambda e: (str(e["map_name"]).lower(), self._natural_key(e["server"])))

            blocks.append((0, self._ACCOUNT_CATEGORY_LABEL[cat], rows if cat != "santa" else [], None))
            if cat != "santa":
                continue
            # Santa: subagrupado por grupo (sem grupo primeiro, depois 1..N).
            ungrouped = [e for e in rows if self._santa_group_number(e) is None]
            grouped: dict[int, list[dict]] = {}
            for e in rows:
                n = self._santa_group_number(e)
                if n is not None:
                    grouped.setdefault(n, []).append(e)
            if ungrouped:
                blocks.append((1, "Sem grupo", ungrouped, None))
            for n in sorted(grouped):
                blocks.append((1, f"Grupo {n}", grouped[n], n))
        return blocks

    def _render_accounts(self, backend_rows: list[dict], saved: set[str], error: str | None) -> None:
        for child in self.accounts_scroll.winfo_children():
            child.destroy()
        self._account_pwd_vars = {}

        entries = self._account_entries(backend_rows, saved)
        self._refresh_santa_group_filter(entries)
        # Os toggles "Dar PT" são recriados a cada render (um por grupo santa).
        self._party_group_vars = {}
        self._party_group_switches = {}

        grid_row = 0
        if error:
            ctk.CTkLabel(
                self.accounts_scroll, text=f"Não consegui buscar do servidor: {error}",
                text_color=COLORS["warning"], wraplength=860, justify="left",
            ).grid(row=grid_row, column=0, sticky="w", padx=12, pady=(8, 0))
            grid_row += 1

        if not entries:
            ctk.CTkLabel(
                self.accounts_scroll,
                text="Nenhuma conta com status no servidor. Cadastre personagens no site ou use '+ Conta manual'.",
                text_color=COLORS["muted"], wraplength=860, justify="left",
            ).grid(row=grid_row, column=0, sticky="w", padx=12, pady=12)
            self.acc_status.configure(text=f"0 contas — {len(saved)} com senha salva")
            return

        visible = [e for e in entries if self._passes_filters(e)]
        if not visible:
            ctk.CTkLabel(
                self.accounts_scroll,
                text="Nenhuma conta corresponde à busca/filtro atual.",
                text_color=COLORS["muted"], wraplength=860, justify="left",
            ).grid(row=grid_row, column=0, sticky="w", padx=12, pady=12)
        else:
            for level, title, rows, group_n in self._account_blocks(visible):
                self._render_account_header(grid_row, title, level, group_n)
                grid_row += 1
                for entry in rows:
                    self._render_account_card(grid_row, entry, entry["login"] in saved)
                    grid_row += 1

        shown, total = len(visible), len(entries)
        if shown == total:
            self.acc_status.configure(text=f"{total} conta(s) — {len(saved)} com senha salva")
        else:
            self.acc_status.configure(
                text=f"{shown}/{total} conta(s) exibidas — {len(saved)} com senha salva"
            )

    def _render_account_header(
        self, grid_row: int, title: str, level: int, group_n: int | None = None
    ) -> None:
        if level == 0:
            ctk.CTkLabel(
                self.accounts_scroll, text=title,
                font=ctk.CTkFont(size=15, weight="bold"), text_color=COLORS["primary"],
            ).grid(row=grid_row, column=0, sticky="w", padx=10, pady=(14, 4))
        elif group_n is not None:
            # Sub-cabeçalho de GRUPO SANTA: título + toggle "Dar PT" do grupo.
            hdr = ctk.CTkFrame(self.accounts_scroll, fg_color="transparent")
            hdr.grid(row=grid_row, column=0, sticky="w", padx=18, pady=(6, 0))
            ctk.CTkLabel(
                hdr, text=f"  • {title}",
                font=ctk.CTkFont(size=12, weight="bold"), text_color=COLORS["muted"],
            ).grid(row=0, column=0, sticky="w")
            self._party_group_switch(hdr, group_n).grid(row=0, column=1, sticky="w", padx=(12, 0))
        else:
            ctk.CTkLabel(
                self.accounts_scroll, text=f"  • {title}",
                font=ctk.CTkFont(size=12, weight="bold"), text_color=COLORS["muted"],
            ).grid(row=grid_row, column=0, sticky="w", padx=18, pady=(6, 0))

    def _render_account_card(self, grid_row: int, info: dict, has_pwd: bool) -> None:
        login = info["login"]
        paused = self._is_no_relog(login)
        card = ctk.CTkFrame(
            self.accounts_scroll,
            fg_color=COLORS["bg2"] if paused else COLORS["bg3"], corner_radius=8,
        )
        card.grid(row=grid_row, column=0, sticky="ew", padx=8, pady=4)
        card.columnconfigure(1, weight=1)

        title = login if not info["nome"] else f"{login}  ·  {info['nome']}"
        ctk.CTkLabel(
            card, text=title, font=ctk.CTkFont(size=13, weight="bold"), text_color=COLORS["text"],
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=10, pady=(8, 0))
        sub = info["status"] or "sem status"
        mark = "🔑 senha salva" if has_pwd else "⚠ sem senha"
        mark_color = COLORS["success"] if has_pwd else COLORS["warning"]
        ctk.CTkLabel(card, text=sub, text_color=COLORS["muted"]).grid(
            row=1, column=0, sticky="w", padx=10, pady=(0, 8)
        )
        ctk.CTkLabel(card, text=mark, text_color=mark_color).grid(
            row=1, column=1, sticky="w", padx=4, pady=(0, 8)
        )

        pwd_var = tk.StringVar()
        self._account_pwd_vars[login] = pwd_var
        ctk.CTkEntry(
            card, textvariable=pwd_var, show="•", width=160,
            placeholder_text="nova senha" if has_pwd else "definir senha",
        ).grid(row=0, column=2, rowspan=2, padx=6)
        ctk.CTkButton(
            card, text="Salvar", width=70, fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"], command=lambda l=login: self._save_one_password(l),
        ).grid(row=0, column=3, rowspan=2, padx=4)
        ctk.CTkButton(
            card, text="Testar", width=70, fg_color=COLORS["bg2"], hover_color=COLORS["hover"],
            command=lambda l=login: self._test_login(l),
        ).grid(row=0, column=4, rowspan=2, padx=4)
        if not info["from_backend"]:
            ctk.CTkButton(
                card, text="Remover", width=80, fg_color=COLORS["error"], hover_color="#DC2626",
                command=lambda l=login: self._remove_account(l),
            ).grid(row=0, column=5, rowspan=2, padx=(4, 8))

        # Coordenadas de parking (parking em safezone). A chave é o NOME do
        # personagem (o mesmo usado no relog); sem nome, não dá para casar no
        # relog, então o botão só aparece quando há nome.
        name = str(info["nome"]).strip()
        if name:
            lbl = tk.StringVar(value=self._coord_btn_label(name))
            ctk.CTkButton(
                card, textvariable=lbl, width=180, fg_color=COLORS["bg2"],
                hover_color=COLORS["hover"],
                command=lambda n=name, l=lbl: self._edit_move_targets(
                    n, on_saved=lambda nn=n, ll=l: ll.set(self._coord_btn_label(nn))
                ),
            ).grid(row=2, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 8))

        # Toggle "não relogar": o agente ignora esta conta (offattack vencido E queda
        # offline) até o usuário desmarcar. Persistido em automation.no_relog_logins,
        # relido a quente pelo orquestrador (sem reiniciar).
        no_relog_var = tk.BooleanVar(value=paused)

        def _toggle_no_relog(l=login, v=no_relog_var, c=card) -> None:
            self._set_no_relog(l, v.get())
            c.configure(fg_color=COLORS["bg2"] if v.get() else COLORS["bg3"])

        ctk.CTkSwitch(
            card, text="Não relogar", variable=no_relog_var, command=_toggle_no_relog,
            progress_color=COLORS["warning"], text_color=COLORS["muted"],
        ).grid(row=2, column=2, columnspan=4, sticky="e", padx=10, pady=(0, 8))

    def _is_no_relog(self, login: str) -> bool:
        """True se o login esta na lista automation.no_relog_logins (case-insensitive)."""
        wanted = str(login).strip().lower()
        current = _get(self.config_data, "automation.no_relog_logins", []) or []
        return wanted in {str(x).strip().lower() for x in current}

    def _set_no_relog(self, login: str, enabled: bool) -> None:
        """Marca/desmarca uma conta como "nao relogar" e persiste no config.json.

        O orquestrador rele a lista a quente (cache por mtime), entao o efeito vale
        sem reiniciar o agente.
        """
        login = str(login).strip().lower()
        current = {
            str(x).strip().lower()
            for x in (_get(self.config_data, "automation.no_relog_logins", []) or [])
        }
        if enabled:
            current.add(login)
        else:
            current.discard(login)
        _set(self.config_data, "automation.no_relog_logins", sorted(current))
        try:
            _write_config(self.config_data)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Erro ao salvar", str(exc))
            return
        self._set_status(
            f"'{login}' marcada para NÃO relogar." if enabled
            else f"'{login}' voltou a relogar."
        )

    def _parking_for(self, char_name: str) -> dict:
        """Config de parking de `char_name`, normalizada: {map_index, move_token, coords}.
        Aceita o formato novo (dict) e o antigo (lista [[x,y]]). Defaults se não houver."""
        targets_map = _get(self.config_data, "automation.move_targets", {}) or {}
        raw = None
        for key, value in targets_map.items():
            if str(key).strip().lower() == char_name.strip().lower():
                raw = value
                break
        map_index, token, raw_coords = None, "", []
        if isinstance(raw, dict):
            raw_coords = raw.get("coords") or []
            token = str(raw.get("move_token", "") or "").strip()
            mi = raw.get("map_index", None)
            try:
                map_index = int(mi) if mi is not None and str(mi).strip() != "" else None
            except (TypeError, ValueError):
                map_index = None
        elif raw:
            raw_coords = raw
        coords = [
            [int(c[0]), int(c[1])]
            for c in raw_coords
            if isinstance(c, (list, tuple)) and len(c) >= 2
        ]
        return {"map_index": map_index, "move_token": token, "coords": coords}

    def _move_targets_for(self, char_name: str) -> list[list[int]]:
        """Coordenadas atuais de `char_name` (match case-insensitive pelo nome)."""
        return self._parking_for(char_name)["coords"]

    def _coord_btn_label(self, char_name: str) -> str:
        """Rótulo do botão de parking do card: mostra o MAPA configurado + nº de coords,
        para o usuário ver de relance onde o char vai parar (ex.: '📍 Atlans · 2')."""
        parking = self._parking_for(char_name)
        n = len(parking["coords"])
        if not n:
            return "📍 Mapa & Coord"
        mi = parking["map_index"]
        where = map_name(mi) if mi is not None else "mapa atual"
        return f"📍 {where} · {n}"

    def _edit_move_targets(self, char_name: str, on_saved=None) -> None:
        """Popup estruturado (campos X/Y, adicionar/remover) das coordenadas de
        parking de um personagem — sem digitar formato à mão (evita erro)."""
        win = ctk.CTkToplevel(self)
        win.title(f"Coordenadas — {char_name}")
        win.geometry("480x720")
        win.transient(self)
        ctk.CTkLabel(
            win, text=f"Coordenadas de parking de “{char_name}”",
            font=ctk.CTkFont(size=14, weight="bold"), wraplength=400, justify="left",
        ).pack(anchor="w", padx=12, pady=(12, 2))
        ctk.CTkLabel(
            win,
            text=(
                "O agente leva o personagem ao MAPA escolhido e anda até UMA destas coordenadas "
                "(sorteada) antes do /offattack. Sem coordenada, este personagem é ignorado. X e Y "
                "são inteiros (tiles do mapa)."
            ),
            text_color=COLORS["muted"], wraplength=400, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 8))

        parking = self._parking_for(char_name)
        NO_MAP = "(sem mapa — anda no mapa atual)"
        ADV = "Outro mapa (avançado)…"

        # Seleção resolvida (lida no _save): vem dos dropdowns base+variação OU do
        # bloco "Avançado" (mapa qualquer + token livre). O formato salvo não muda.
        sel = {"map_index": parking["map_index"], "token": parking["move_token"]}
        dest_var = tk.StringVar(value="")
        base_var = tk.StringVar()
        variation_var = tk.StringVar()
        adv_map_var = tk.StringVar(value="(nenhum mapa escolhido)")
        adv_token_var = tk.StringVar(value="")

        def _refresh_dest() -> None:
            mi, tok = sel["map_index"], sel["token"]
            if mi is None and not tok:
                dest_var.set("Destino: anda só no mapa atual (sem troca de mapa).")
            else:
                where = map_name(mi) if mi is not None else "mapa atual"
                dest_var.set(f"Destino: /move {tok or '—'}  →  {where}")

        def _on_base(choice: str) -> None:
            if choice == ADV:
                variation_menu.configure(values=["—"], state="disabled")
                variation_var.set("—")
                _show_advanced()
                sel["map_index"] = _adv_index()
                sel["token"] = adv_token_var.get().strip()
                _refresh_dest()
                return
            _hide_advanced()
            if choice == NO_MAP:
                variation_menu.configure(values=["—"], state="disabled")
                variation_var.set("—")
                sel["map_index"], sel["token"] = None, ""
                _refresh_dest()
                return
            toks = tokens_for_base(choice) or ["—"]
            variation_menu.configure(values=toks, state="normal")
            variation_var.set(toks[0])
            dest = next((d for d in MOVE_DESTINATIONS if d["label"] == choice), None)
            sel["map_index"] = dest["map_index"] if dest else None
            sel["token"] = toks[0] if toks[0] != "—" else ""
            _refresh_dest()

        def _on_variation(choice: str) -> None:
            sel["token"] = "" if choice == "—" else choice
            _refresh_dest()

        mapfr = ctk.CTkFrame(win, fg_color=COLORS["bg2"])
        mapfr.pack(fill="x", padx=12, pady=(0, 6))
        ctk.CTkLabel(mapfr, text="Mapa base:", text_color=COLORS["text"]).grid(
            row=0, column=0, padx=(8, 4), pady=(8, 4), sticky="w"
        )
        base_menu = ctk.CTkOptionMenu(
            mapfr, variable=base_var, command=_on_base, width=240,
            values=[NO_MAP] + move_base_labels() + [ADV],
        )
        base_menu.grid(row=0, column=1, padx=4, pady=(8, 4), sticky="w")
        ctk.CTkLabel(mapfr, text="Variação:", text_color=COLORS["text"]).grid(
            row=1, column=0, padx=(8, 4), pady=(0, 4), sticky="w"
        )
        variation_menu = ctk.CTkOptionMenu(
            mapfr, variable=variation_var, command=_on_variation, width=240, values=["—"],
        )
        variation_menu.grid(row=1, column=1, padx=4, pady=(0, 4), sticky="w")
        ctk.CTkLabel(
            mapfr,
            text=(
                "Variações vão ao MESMO mapa, em locais diferentes (ex.: Elbeland → "
                "elbeland / elbeland2 / elbeland3). Escolha “Outro mapa (avançado)” para "
                "qualquer outro mapa. “Sem mapa” = só anda no mapa atual."
            ),
            text_color=COLORS["muted"], wraplength=400, justify="left",
        ).grid(row=2, column=0, columnspan=2, padx=8, pady=(2, 4), sticky="w")
        ctk.CTkLabel(
            mapfr, textvariable=dest_var, text_color=COLORS["text"],
            wraplength=400, justify="left",
        ).grid(row=3, column=0, columnspan=2, padx=8, pady=(0, 8), sticky="w")

        # ── Avançado (recolhido): qualquer mapa via busca + rolagem + token livre ──
        all_maps = [(i, f"{i} — {MAPS[i]}") for i in sorted(MAPS)]

        def _adv_index() -> int | None:
            try:
                return int(adv_map_var.get().split("—", 1)[0].strip())
            except (ValueError, IndexError):
                return None

        advfr = ctk.CTkFrame(win, fg_color=COLORS["bg2"])  # empacotado sob demanda
        advfr.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(advfr, text="Mapa:", text_color=COLORS["text"]).grid(
            row=0, column=0, padx=(8, 4), pady=(8, 2), sticky="w"
        )
        ctk.CTkLabel(advfr, textvariable=adv_map_var, text_color=COLORS["muted"]).grid(
            row=0, column=1, padx=4, pady=(8, 2), sticky="w"
        )
        search_var = tk.StringVar(value="")
        ctk.CTkEntry(
            advfr, textvariable=search_var, placeholder_text="buscar mapa…",
        ).grid(row=1, column=0, columnspan=2, padx=8, pady=2, sticky="we")
        adv_list = ctk.CTkScrollableFrame(advfr, fg_color=COLORS["bg3"], height=150)
        adv_list.grid(row=2, column=0, columnspan=2, padx=8, pady=2, sticky="we")

        def _pick_adv(idx: int, label: str) -> None:
            adv_map_var.set(label)
            sel["map_index"] = idx
            _refresh_dest()

        def _rebuild_adv_list(*_a) -> None:
            for w in adv_list.winfo_children():
                w.destroy()
            needle = search_var.get().strip().lower()
            shown = 0
            for idx, label in all_maps:
                if needle and needle not in label.lower():
                    continue
                ctk.CTkButton(
                    adv_list, text=label, anchor="w", height=26,
                    fg_color="transparent", hover_color=COLORS["hover"],
                    command=lambda i=idx, l=label: _pick_adv(i, l),
                ).pack(fill="x", padx=2, pady=1)
                shown += 1
                if not needle and shown >= 60:
                    break  # sem busca: mostra os primeiros (use a busca p/ achar o resto)

        search_var.trace_add("write", _rebuild_adv_list)

        def _adv_token_changed(*_a) -> None:
            sel["token"] = adv_token_var.get().strip()
            _refresh_dest()

        adv_token_var.trace_add("write", _adv_token_changed)
        ctk.CTkLabel(advfr, text="Token /move:", text_color=COLORS["text"]).grid(
            row=3, column=0, padx=(8, 4), pady=(2, 8), sticky="w"
        )
        ctk.CTkEntry(
            advfr, textvariable=adv_token_var, width=160, placeholder_text="ex.: kanturu1",
        ).grid(row=3, column=1, padx=4, pady=(2, 8), sticky="w")

        adv_shown = {"v": False}

        def _show_advanced() -> None:
            if not adv_shown["v"]:
                advfr.pack(fill="x", padx=12, pady=(0, 6), before=body)
                adv_shown["v"] = True
                if not adv_list.winfo_children():
                    _rebuild_adv_list()

        def _hide_advanced() -> None:
            if adv_shown["v"]:
                advfr.pack_forget()
                adv_shown["v"] = False

        def _init_selection() -> None:
            tok = (parking["move_token"] or "").strip()
            dest = move_destination_for_token(tok)
            if dest is not None:
                base_var.set(dest["label"])
                _on_base(dest["label"])
                variation_var.set(tok)
                _on_variation(tok)
            elif parking["map_index"] is not None or tok:
                if parking["map_index"] is not None:
                    adv_map_var.set(f"{parking['map_index']} — {map_name(parking['map_index'])}")
                adv_token_var.set(tok)
                base_var.set(ADV)
                _on_base(ADV)
            else:
                base_var.set(NO_MAP)
                _on_base(NO_MAP)

        body = ctk.CTkScrollableFrame(win, fg_color=COLORS["bg2"])
        body.pack(fill="both", expand=True, padx=12, pady=4)
        rows: list[dict] = []

        def add_row(x: Any = "", y: Any = "") -> None:
            fr = ctk.CTkFrame(body, fg_color="transparent")
            fr.pack(fill="x", pady=3)
            ctk.CTkLabel(fr, text="X:", text_color=COLORS["text"]).pack(side="left", padx=(4, 2))
            xv = tk.StringVar(value="" if x == "" else str(int(x)))
            ctk.CTkEntry(fr, textvariable=xv, width=80).pack(side="left", padx=(0, 10))
            ctk.CTkLabel(fr, text="Y:", text_color=COLORS["text"]).pack(side="left", padx=(0, 2))
            yv = tk.StringVar(value="" if y == "" else str(int(y)))
            ctk.CTkEntry(fr, textvariable=yv, width=80).pack(side="left", padx=(0, 10))
            entry = {"x": xv, "y": yv, "frame": fr}
            rows.append(entry)

            def _remove() -> None:
                if entry in rows:
                    rows.remove(entry)
                fr.destroy()

            ctk.CTkButton(
                fr, text="✕", width=30, fg_color=COLORS["error"], hover_color="#DC2626",
                command=_remove,
            ).pack(side="right", padx=(0, 4))

        for coord in self._move_targets_for(char_name):
            add_row(coord[0], coord[1])
        if not rows:
            add_row()

        # Pré-seleciona os dropdowns (ou abre o Avançado) a partir da config salva.
        # Depois de `body` existir (o Avançado é empacotado com before=body).
        _init_selection()

        actions = ctk.CTkFrame(win, fg_color="transparent")
        actions.pack(fill="x", padx=12, pady=(4, 0))
        ctk.CTkButton(
            actions, text="+ Adicionar coordenada", fg_color=COLORS["bg3"],
            hover_color=COLORS["hover"], command=lambda: add_row(),
        ).pack(side="left")

        def _save() -> None:
            coords: list[list[int]] = []
            for entry in rows:
                xs, ys = entry["x"].get().strip(), entry["y"].get().strip()
                if not xs and not ys:
                    continue  # linha em branco: ignora
                try:
                    coords.append([int(xs), int(ys)])
                except ValueError:
                    messagebox.showerror(
                        "Coordenada inválida",
                        f"X e Y devem ser números inteiros (recebido X='{xs}' Y='{ys}').",
                    )
                    return
            map_index = sel["map_index"]
            token = (sel["token"] or "").strip()
            if map_index is not None and not token:
                messagebox.showerror(
                    "Token do /move",
                    "Você escolheu um mapa mas não há token de /move (ex.: atlans, elbeland2). "
                    "Escolha uma variação, preencha o token no Avançado, ou selecione “sem mapa”.",
                )
                return
            targets_map = dict(_get(self.config_data, "automation.move_targets", {}) or {})
            # remove qualquer chave equivalente (case-insensitive) e regrava
            targets_map = {
                k: v for k, v in targets_map.items()
                if str(k).strip().lower() != char_name.strip().lower()
            }
            if coords:
                if map_index is not None or token:
                    targets_map[char_name] = {
                        "map_index": map_index, "move_token": token, "coords": coords,
                    }
                else:
                    targets_map[char_name] = coords  # sem mapa -> formato simples (retrocompat)
            _set(self.config_data, "automation.move_targets", targets_map)
            try:
                _write_config(self.config_data)
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror("Erro ao salvar", str(exc))
                return
            where = f" no mapa {map_name(map_index)}" if map_index is not None else ""
            self._set_status(f"Parking de '{char_name}' salvo ({len(coords)} coord{where}).")
            win.destroy()
            if on_saved is not None:
                on_saved()

        bar = ctk.CTkFrame(win, fg_color="transparent")
        bar.pack(fill="x", padx=12, pady=(8, 12))
        ctk.CTkButton(
            bar, text="Cancelar", width=110, fg_color=COLORS["bg3"],
            hover_color=COLORS["hover"], command=win.destroy,
        ).pack(side="left")
        ctk.CTkButton(
            bar, text="Salvar", width=110, fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"], command=_save,
        ).pack(side="right")
        win.after(120, win.lift)

    def _save_one_password(self, login: str) -> None:
        var = self._account_pwd_vars.get(login)
        senha = var.get() if var else ""
        if not senha:
            messagebox.showinfo("Senha", "Digite a nova senha desta conta primeiro.")
            return
        try:
            credentials.set_password(login, senha)
        except Exception as exc:
            messagebox.showerror("Erro ao salvar", str(exc))
            return
        self._set_status(f"Senha salva para '{login}'.")
        self._refresh_accounts()

    def _save_all_passwords(self) -> None:
        pending = {l: v.get() for l, v in self._account_pwd_vars.items() if v.get().strip()}
        if not pending:
            messagebox.showinfo("Senhas", "Preencha a senha de pelo menos uma conta.")
            return
        saved = 0
        for login, senha in pending.items():
            try:
                credentials.set_password(login, senha)
                saved += 1
            except Exception as exc:
                self._set_status(f"Erro ao salvar '{login}': {exc}")
        self._set_status(f"{saved} senha(s) salva(s).")
        self._refresh_accounts()

    def _apply_default_password(self) -> None:
        """Grava a mesma senha (padrão) para TODAS as contas da lista."""
        senha = self.default_pwd_var.get().strip()
        if not senha:
            messagebox.showinfo("Senha padrão", "Digite a senha padrão primeiro.")
            return
        logins = sorted(self._account_pwd_vars.keys())
        if not logins:
            messagebox.showinfo("Senha padrão", "Nenhuma conta na lista. Use '↻ Atualizar lista' primeiro.")
            return
        if not messagebox.askyesno(
            "Senha padrão",
            f"Aplicar esta senha a TODAS as {len(logins)} conta(s) da lista?\n"
            "As senhas já salvas serão sobrescritas. Você ainda pode alterar cada conta "
            "individualmente depois, no cartão dela.",
        ):
            return
        saved = 0
        for login in logins:
            try:
                credentials.set_password(login, senha)
                saved += 1
            except Exception as exc:
                self._set_status(f"Erro ao salvar '{login}': {exc}")
        self.default_pwd_var.set("")
        self._set_status(f"Senha padrão aplicada a {saved} conta(s).")
        self._refresh_accounts()

    def _add_manual_account(self) -> None:
        dialog = ctk.CTkInputDialog(text="Login da conta (manual):", title="Conta manual")
        login = (dialog.get_input() or "").strip()
        if not login:
            return
        pwd_dialog = ctk.CTkInputDialog(text=f"Senha de '{login}':", title="Conta manual")
        senha = (pwd_dialog.get_input() or "").strip()
        if not senha:
            return
        try:
            credentials.set_password(login, senha)
        except Exception as exc:
            messagebox.showerror("Erro ao salvar", str(exc))
            return
        self._set_status(f"Conta manual '{login.lower()}' salva.")
        self._refresh_accounts()

    def _remove_account(self, login: str) -> None:
        if not messagebox.askyesno("Remover senha", f"Remover a senha salva de '{login}'?"):
            return
        try:
            credentials.remove(login)
        except Exception as exc:
            messagebox.showerror("Erro ao remover", str(exc))
            return
        self._set_status(f"Senha de '{login}' removida.")
        self._refresh_accounts()

    def _test_login(self, login: str) -> None:
        if self.process and self.process.poll() is None:
            messagebox.showwarning("Agente rodando", "Pare a execução atual antes de testar um login.")
            return
        # A senha vem do store DPAPI (fallback no fluxo run); nao gravamos em config.json.
        _set(self.config_data, "account", _get(self.config_data, "account", {}) or {})
        _set(self.config_data, "account.username", login)
        _set(self.config_data, "account.password", "")
        self.tabs.set("Logs & Controle")
        self._set_status(f"Testando login de '{login}'...")
        self.start_bot("run")

    # ── aba 3: Configurações ─────────────────────────────────────────────────────
    def _build_settings_tab(self, parent: ctk.CTkFrame) -> None:
        scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        scroll.grid(row=0, column=0, sticky="nsew")
        scroll.columnconfigure(1, weight=1)
        r = 0

        # ── Relog automático ──
        r = self._section(scroll, r, "Relog automático")
        ctk.CTkLabel(
            scroll,
            text=(
                "Com o agente iniciado, ele SEMPRE reloga as contas cujo /offattack venceu — "
                "isso é automático e não pode ser desligado. A opção abaixo é um gatilho a mais."
            ),
            text_color=COLORS["muted"], wraplength=820, justify="left",
        ).grid(row=r, column=0, columnspan=3, sticky="w", pady=(0, 6))
        r += 1
        r = self._switch(
            scroll, r, "Também relogar contas que caírem offline (sem morte)",
            "backend.offline_relog_enabled",
            "O agente detecta contas com offattack ativo que ficaram offline SEM terem morrido e "
            "as reloga. Mortes nunca são relogadas; uma queda que ainda pode ser morte aguarda a "
            "confirmação antes de qualquer ação.",
        )

        # ── Farm ──
        r = self._section(scroll, r, "Farm")
        r = self._switch(
            scroll, r, "Iniciar o Helper de farm ao entrar no jogo",
            "automation.memory_ui_start_helper",
            "Liga a auto-caça assim que o personagem entra. Desligue para o personagem apenas "
            "logar e ficar parado (os comandos de chat abaixo continuam sendo enviados).",
        )
        r = self._switch(
            scroll, r, "Voltar ao ponto de farm (parking) quando não puder usar /offattack",
            "automation.move_enabled",
            "Quando o /offattack é recusado (personagem numa cidade/safezone), o agente anda até "
            "uma das coordenadas cadastradas daquela conta. Cadastre as coordenadas na aba "
            "\"Cadastro de Contas\" (botão \"Coordenadas\" no cartão da conta). Conta sem "
            "coordenada é ignorada.",
        )

        # ── Comandos no chat ──
        r = self._section(scroll, r, "Comandos no chat (após logar)")
        r = self._build_chat_commands(scroll, r)

        # ── Avisos ──
        r = self._section(scroll, r, "Avisos")
        r = self._entry(
            scroll, r, "Avisar no Telegram quando o ZEN ficar abaixo de",
            "automation.low_zen_threshold",
            "O agente lê o ZEN ('dinheiro') de cada personagem ao relogar e avisa quando fica "
            "abaixo deste valor. 0 desliga o aviso. Vale para todas as contas. Padrão: 100000000.",
        )

        # ── Desempenho ──
        r = self._section(scroll, r, "Desempenho (muitos clientes)")
        r = self._switch(
            scroll, r, "Abrir o jogo em janela menor (economiza CPU/GPU)",
            "game.memory_ui_resize_window",
            "Como a interface é acionada pela memória (sem depender de pixels), a janela pode "
            "abrir bem menor. Recomendado quando você roda muitos clientes ao mesmo tempo.",
        )

        # Salvar onde se edita: botão no rodapé da aba.
        save_bar = ctk.CTkFrame(scroll, fg_color="transparent")
        save_bar.grid(row=r, column=0, columnspan=3, sticky="w", pady=(18, 6))
        ctk.CTkButton(
            save_bar, text="Salvar configurações", fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"], command=self.save_config,
        ).grid(row=0, column=0)

    def _build_chat_commands(self, parent: ctk.CTkFrame, row: int) -> int:
        parent.columnconfigure(1, weight=1)
        ctk.CTkLabel(
            parent,
            text=(
                "Marque os comandos que o agente digita no chat (na ordem). /offattack deve ser o "
                "último. Use \"Status\" para enviar um comando só em certos status (vazio = todos)."
            ),
            text_color=COLORS["muted"], wraplength=820, justify="left",
        ).grid(row=row, column=0, columnspan=3, sticky="w", pady=(0, 6))
        row += 1
        self.chat_cmd_rows = []
        for index, command in enumerate(self._configured_chat_commands()):
            enabled_var = tk.BooleanVar(value=bool(command.get("enabled")))
            text_var = tk.StringVar(value=str(command.get("text") or ""))
            status_list = list(command.get("status") or [])
            status_label = tk.StringVar(value=self._status_button_label(status_list))
            entry = {
                "enabled": enabled_var, "text": text_var,
                "status": status_list, "label": status_label,
            }
            self.chat_cmd_rows.append(entry)
            ctk.CTkCheckBox(parent, text="", variable=enabled_var, width=28).grid(
                row=row, column=0, sticky="w", pady=3
            )
            ctk.CTkEntry(parent, textvariable=text_var).grid(
                row=row, column=1, sticky="ew", padx=(0, 4), pady=3
            )
            ctk.CTkButton(
                parent, textvariable=status_label, width=130, fg_color=COLORS["bg3"],
                hover_color=COLORS["hover"], command=lambda i=index: self._edit_command_status(i),
            ).grid(row=row, column=2, sticky="e", padx=(0, 4), pady=3)
            row += 1
        # Carrega os status existentes (do /dashboard/live) em background.
        self._load_available_statuses()
        return row

    def _status_button_label(self, status_list: list[str]) -> str:
        n = len([s for s in status_list if str(s).strip()])
        if n == 0:
            return "Status: todos"
        if n == 1:
            return f"Status: {status_list[0]}"
        return f"Status: {n} selecionados"

    def _configured_chat_commands(self) -> list[dict]:
        commands = _get(self.config_data, "automation.chat_commands", None)
        result: list[dict] = []
        if isinstance(commands, list):
            for command in commands:
                if isinstance(command, dict):
                    raw_status = command.get("status")
                    status = [str(s).strip() for s in raw_status if str(s).strip()] if isinstance(raw_status, list) else []
                    result.append({
                        "enabled": bool(command.get("enabled")),
                        "text": str(command.get("text") or ""),
                        "status": status,
                    })
        if not result:
            result = [
                {"enabled": False, "text": "/dropstars", "status": []},
                {"enabled": False, "text": "/re auto 1807", "status": []},
                {"enabled": True, "text": "/offattack", "status": []},
            ]
        return result

    # ── filtro de status dos comandos ────────────────────────────────────────────
    def _load_available_statuses(self) -> None:
        """Busca os status_geral em uso (do /dashboard/live) em background."""
        if self.api is None:
            return
        def _work() -> None:
            statuses: list[str] = []
            try:
                live = self.api.get_live()
                rows = live.get("rows", []) if isinstance(live, dict) else []
                seen = {str(r.get("status_geral") or "").strip().lower() for r in rows}
                statuses = sorted(s for s in seen if s)
            except ApiError:
                return
            self._run_on_ui(lambda: setattr(self, "_available_statuses", statuses))
        threading.Thread(target=_work, daemon=True).start()

    def _edit_command_status(self, index: int) -> None:
        """Popup com checkbox por status existente para o comando `index`."""
        if index >= len(self.chat_cmd_rows):
            return
        entry = self.chat_cmd_rows[index]
        current = [str(s).strip() for s in entry["status"] if str(s).strip()]
        # Une os status disponiveis com os ja selecionados (preserva os que nao
        # aparecem mais na lista atual do backend).
        options = sorted({*(s.lower() for s in self._available_statuses), *(s.lower() for s in current)})

        win = ctk.CTkToplevel(self)
        win.title("Status do comando")
        win.geometry("360x420")
        win.transient(self)
        ctk.CTkLabel(
            win, text=f"Enviar \"{entry['text'].get()}\" em quais status?",
            wraplength=320, justify="left",
        ).pack(anchor="w", padx=12, pady=(12, 2))
        ctk.CTkLabel(
            win, text="Nada marcado = enviado em TODOS os status.",
            text_color=COLORS["muted"], wraplength=320, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 8))

        body = ctk.CTkScrollableFrame(win, fg_color=COLORS["bg2"])
        body.pack(fill="both", expand=True, padx=12, pady=4)
        vars_by_status: dict[str, tk.BooleanVar] = {}
        if not options:
            ctk.CTkLabel(
                body, text="Nenhum status encontrado. Abra o app logado e com o painel populado.",
                text_color=COLORS["muted"], wraplength=300, justify="left",
            ).pack(anchor="w", padx=6, pady=6)
        else:
            current_lower = {s.lower() for s in current}
            for status in options:
                var = tk.BooleanVar(value=status in current_lower)
                vars_by_status[status] = var
                ctk.CTkCheckBox(body, text=status, variable=var).pack(anchor="w", padx=6, pady=2)

        def _save() -> None:
            selected = [s for s, v in vars_by_status.items() if v.get()]
            entry["status"] = selected
            entry["label"].set(self._status_button_label(selected))
            win.destroy()

        bar = ctk.CTkFrame(win, fg_color="transparent")
        bar.pack(fill="x", padx=12, pady=(4, 12))
        ctk.CTkButton(
            bar, text="↻ Atualizar", width=110, fg_color=COLORS["bg3"],
            hover_color=COLORS["hover"], command=self._load_available_statuses,
        ).pack(side="left")
        ctk.CTkButton(
            bar, text="Salvar", width=110, fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"], command=_save,
        ).pack(side="right")
        win.after(120, win.lift)

    # ── aba 4: Logs & Controle ───────────────────────────────────────────────────
    def _build_logs_tab(self, parent: ctk.CTkFrame) -> None:
        parent.rowconfigure(1, weight=1)

        controls = ctk.CTkFrame(parent, fg_color=COLORS["bg2"], corner_radius=8)
        controls.grid(row=0, column=0, sticky="ew", padx=4, pady=(2, 8))
        # 6 colunas iguais -> os botões ficam com a MESMA largura e alinhados numa
        # única linha. Iniciar/Parar ficam SÓ na barra de status (não duplicar aqui).
        for i in range(6):
            controls.columnconfigure(i, weight=1, uniform="logbtns")

        ctk.CTkButton(
            controls, text="Inspecionar", fg_color=COLORS["bg3"], hover_color=COLORS["hover"],
            command=lambda: self.start_bot("inspect"),
        ).grid(row=0, column=0, sticky="ew", padx=6, pady=10)
        ctk.CTkButton(
            controls, text="Testar 1 conta", fg_color=COLORS["bg3"], hover_color=COLORS["hover"],
            command=lambda: self.start_bot("run"),
        ).grid(row=0, column=1, sticky="ew", padx=6, pady=10)
        ctk.CTkButton(
            controls, text="Salvar config", fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"], command=self.save_config,
        ).grid(row=0, column=2, sticky="ew", padx=6, pady=10)
        ctk.CTkButton(
            controls, text="Limpar log", fg_color=COLORS["bg3"], hover_color=COLORS["hover"],
            command=self._clear_log,
        ).grid(row=0, column=3, sticky="ew", padx=6, pady=10)
        ctk.CTkButton(
            controls, text="Pasta de logs", fg_color=COLORS["bg3"], hover_color=COLORS["hover"],
            command=self._open_logs_folder,
        ).grid(row=0, column=4, sticky="ew", padx=6, pady=10)
        ctk.CTkButton(
            controls, text="Exportar", fg_color=COLORS["bg3"], hover_color=COLORS["hover"],
            command=self._export_diagnostics,
        ).grid(row=0, column=5, sticky="ew", padx=6, pady=10)

        self.log_text = ctk.CTkTextbox(
            parent, fg_color="#0B1220", text_color="#CBD5E1", wrap="word",
            font=ctk.CTkFont(family="Consolas", size=12),
        )
        self.log_text.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 4))
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _resolve_icon_path(self) -> str | None:
        """Acha o icon.ico (frozen via _MEIPASS, ao lado do .exe ou no repo em dev)."""
        from .paths import bundled_file, executable_dir

        candidates = [
            bundled_file("icon.ico"),                       # PyInstaller (--add-data)
            executable_dir() / "icon.ico",                  # ao lado do .exe
            Path(__file__).resolve().parents[2] / "icon.ico",  # dev: agent/icon.ico
        ]
        for path in candidates:
            try:
                if path.is_file():
                    return str(path)
            except Exception:
                continue
        return None

    def _apply_window_icon(self) -> None:
        if not getattr(self, "_icon_path", None):
            return
        try:
            self.iconbitmap(self._icon_path)
        except Exception:
            pass

    def _open_logs_folder(self) -> None:
        """Abre a pasta com o log detalhado (para o dono enviar quando precisar)."""
        from .paths import AGENT_DATA_DIR

        logs_dir = AGENT_DATA_DIR / "logs"
        try:
            logs_dir.mkdir(parents=True, exist_ok=True)
            os.startfile(str(logs_dir))  # type: ignore[attr-defined]  # Windows
        except Exception as exc:
            messagebox.showwarning("Logs", f"Nao consegui abrir a pasta de logs:\n{exc}")

    def _export_diagnostics(self) -> None:
        """Gera o ZIP de diagnóstico na Área de Trabalho (logs + ambiente + config sem segredos).

        Roda em thread: o snapshot consulta o /health do backend (até ~3s) e
        congelaria a GUI. Os messageboxes voltam pela fila da main thread.
        """
        def _work() -> None:
            try:
                from . import diagnostics
                path = diagnostics.export_diagnostics_zip(CONFIG_PATH, self.config_data)
            except Exception as exc:
                self._run_on_ui(lambda exc=exc: messagebox.showerror(
                    "Exportar diagnóstico", f"Não consegui gerar o arquivo de diagnóstico:\n{exc}",
                ))
                return
            self._run_on_ui(lambda: messagebox.showinfo(
                "Exportar diagnóstico",
                f"Arquivo salvo em:\n{path}\n\nEnvie esse arquivo para o suporte (não contém senhas).",
            ))

        threading.Thread(target=_work, daemon=True).start()

    # ── helpers de formulário ────────────────────────────────────────────────────
    def _entry(
        self, parent: ctk.CTkFrame, row: int, label: str, path: str, help_text: str,
        browse: bool = False, browse_dir: bool = False, browse_file: bool = False,
        password: bool = False,
    ) -> int:
        ctk.CTkLabel(parent, text=label, text_color=COLORS["text"]).grid(
            row=row, column=0, sticky="w", padx=(2, 8), pady=(8, 2)
        )
        var = tk.StringVar()
        self.vars[path] = var
        entry = ctk.CTkEntry(parent, textvariable=var, show="•" if password else "")
        entry.grid(row=row, column=1, sticky="ew", padx=(0, 6), pady=(8, 2))
        if browse or browse_dir or browse_file:
            cmd = (
                (lambda: self._browse_dir(path)) if browse_dir
                else (lambda: self._browse_file(path)) if browse_file
                else (lambda: self._browse_executable(path))
            )
            ctk.CTkButton(
                parent, text="Procurar", width=90, fg_color=COLORS["bg3"],
                hover_color=COLORS["hover"], command=cmd,
            ).grid(row=row, column=2, padx=(0, 2), pady=(8, 2))
        row += 1
        if help_text:
            ctk.CTkLabel(
                parent, text=help_text, text_color=COLORS["muted"], wraplength=760, justify="left",
            ).grid(row=row, column=1, columnspan=2, sticky="w", pady=(0, 4))
            row += 1
        return row

    def _switch(self, parent: ctk.CTkFrame, row: int, label: str, path: str, help_text: str) -> int:
        var = tk.BooleanVar()
        self.vars[path] = var
        ctk.CTkSwitch(
            parent, text=label, variable=var, progress_color=COLORS["primary"],
            text_color=COLORS["text"],
        ).grid(row=row, column=0, columnspan=3, sticky="w", pady=(8, 2))
        row += 1
        if help_text:
            ctk.CTkLabel(
                parent, text=help_text, text_color=COLORS["muted"], wraplength=800, justify="left",
            ).grid(row=row, column=0, columnspan=3, sticky="w", padx=(8, 0), pady=(0, 4))
            row += 1
        return row

    def _section(self, parent: ctk.CTkFrame, row: int, title: str) -> int:
        ctk.CTkLabel(
            parent, text=title, font=ctk.CTkFont(size=15, weight="bold"), text_color=COLORS["primary"],
        ).grid(row=row, column=0, columnspan=3, sticky="w", pady=(14, 4))
        return row + 1

    # ── carregar/salvar config ───────────────────────────────────────────────────
    def _load_vars(self) -> None:
        for path, var in self.vars.items():
            value = _get(self.config_data, path, "")
            if isinstance(var, tk.BooleanVar):
                var.set(bool(value))
            else:
                var.set("" if value is None else str(value))

    def save_config(self) -> None:
        try:
            for path, var in self.vars.items():
                value = var.get()
                if isinstance(var, tk.BooleanVar):
                    _set(self.config_data, path, bool(value))
                elif path.startswith("backend."):
                    if path == "backend.config_ini_path":
                        _set(self.config_data, path, _none_if_blank(str(value)) or "")
                    else:
                        _set(self.config_data, path, str(value).strip())
                elif path == "automation.low_zen_threshold":
                    # Inteiro tolerante a separador de milhar (ex.: "100.000.000" pt-BR):
                    # mantém só os dígitos. Vazio -> None (orquestrador trata como desligado).
                    digits = "".join(ch for ch in str(value) if ch.isdigit())
                    _set(self.config_data, path, int(digits) if digits else None)
                else:
                    _set(self.config_data, path, str(value))
            # Modo memória é o único suportado pela GUI: garante ligado ao salvar
            # (corrige configs antigas que estejam no modo clique).
            _set(self.config_data, "input.memory_ui.enabled", True)
            commands = [
                {
                    "enabled": bool(entry["enabled"].get()),
                    "text": entry["text"].get().strip(),
                    "status": [s for s in entry["status"] if str(s).strip()],
                }
                for entry in self.chat_cmd_rows
            ]
            _set(self.config_data, "automation.chat_commands", commands)
            _write_config(self.config_data)
            self._set_status(f"Config salvo em {CONFIG_PATH.name}")
        except Exception as exc:
            messagebox.showerror("Erro ao salvar", str(exc))

    # ── detecção do config.ini ───────────────────────────────────────────────────
    def _detect_config_ini(self) -> None:
        self._config_ini_status.set("Procurando...")
        self.update_idletasks()
        try:
            found = megamu_config.find_config_file(refresh=True)
        except Exception as exc:
            self._config_ini_status.set(f"Erro: {exc}")
            return
        if found:
            self.vars["backend.config_ini_path"].set(str(found))
            self._config_ini_status.set("Encontrado")
            # Aproveita a pasta encontrada para autopreencher o launcher se o
            # campo do executavel estiver vazio.
            if not self.vars["game.executable_path"].get().strip():
                self._detect_launcher(silent=True)
        else:
            self._config_ini_status.set("Não encontrado - selecione manualmente")

    def _detect_launcher(self, silent: bool = False) -> None:
        if not silent:
            self._launcher_status.set("Procurando...")
            self.update_idletasks()
        try:
            found = megamu_config.find_launcher_exe(
                self.vars["backend.config_ini_path"].get().strip() or None
            )
        except Exception as exc:
            self._launcher_status.set(f"Erro: {exc}")
            return
        if found:
            self.vars["game.executable_path"].set(str(found))
            self._launcher_status.set("Encontrado")
        elif not silent:
            self._launcher_status.set("Não encontrado - selecione manualmente")

    # ── RVAs IL2CPP (servidos pelo backend) ──────────────────────────────────────
    def _sync_runtime_rvas_worker(self) -> None:
        """Busca os RVAs do backend, mescla e regrava o config.json (best-effort).

        Roda em thread de worker (a chamada HTTP tem timeout de 20s e congelava a
        GUI sem rede); o log vai pela output_queue, drenada na main thread, e a
        escrita usa o config_data já com os campos da UI aplicados pelo save_config.
        """
        if self.api is None:
            return
        try:
            from . import runtime_config
            if runtime_config.fetch_and_merge(self.config_data, self.api):
                from . import diagnostics
                diagnostics.mark_runtime_rvas_applied()
                _write_config(self.config_data)
                self.output_queue.put("RVAs IL2CPP atualizados a partir do backend.\n")
        except Exception as exc:
            self.output_queue.put(f"Aviso: não foi possível buscar RVAs do backend: {exc}\n")

    # ── execução do bot (subprocesso) ────────────────────────────────────────────
    def start_bot(self, command: str, _auto: bool = False) -> None:
        if self._starting or (self.process and self.process.poll() is None):
            if not _auto:
                messagebox.showwarning(
                    "Agente rodando", "Já existe uma execução em andamento. Use Parar antes."
                )
            return
        # Inicio manual (botao/tray): zera o controle de auto-restart e a flag de
        # parada. Inicio automatico preserva o contador (cap anti crash-loop).
        if not _auto:
            self._user_stopped = False
            self._restart_count = 0
            self._restart_window_start = time.monotonic()
        self._starting = True
        # Os campos da UI precisam ser aplicados na main thread (tkinter); o resto
        # da preparação envolve rede e roda no worker para não congelar a janela.
        self.save_config()
        self._append_log(f"\n=== {command.upper()} ===\n")
        self._set_status(f"Preparando: {command}...")
        threading.Thread(target=self._start_bot_worker, args=(command,), daemon=True).start()

    def _start_bot_worker(self, command: str) -> None:
        """Prepara (chamadas de rede) e lança o subprocesso fora da main thread.

        Buscar RVAs e validar a sessão do orquestrador são requests com timeout de
        20s; na main thread congelavam a GUI quando a rede caía. Toda atualização
        de widget daqui é agendada via _run_on_ui/output_queue.
        """
        try:
            # RVAs IL2CPP do backend -> config.json (agent/run/inspect leem o
            # arquivo). Best-effort; o save_config acima já gravou os campos da UI.
            self._sync_runtime_rvas_worker()
            # Garante a sessao do slot do orquestrador (subprocesso). Necessario
            # quando o app reabriu com a sessao restaurada e o slot nao existe.
            if command in ("agent", "run", "inspect"):
                self._ensure_orchestrator_session()
            if getattr(sys, "frozen", False):
                # No .exe empacotado nao ha "-m src.relogbot"; o proprio exe
                # despacha o comando (ver run_agent.py).
                args = [sys.executable, command, "--config", str(CONFIG_PATH)]
            else:
                args = [sys.executable, "-m", "src.relogbot", "--config", str(CONFIG_PATH), command]
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            # Lemos o pipe como UTF-8; force o subprocesso a ESCREVER em UTF-8 tambem
            # (senao usaria o code page do Windows e o log viria com mojibake). O
            # reconfigure() no __main__ ja cobre; o env e cinto-e-suspensorio (vale
            # antes do reconfigure rodar e e honrado pelo .exe PyInstaller).
            child_env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
            try:
                self.process = subprocess.Popen(
                    args, cwd=PROJECT_ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", creationflags=flags,
                    env=child_env,
                )
            except Exception as exc:
                self._run_on_ui(lambda exc=exc: messagebox.showerror("Erro ao iniciar", str(exc)))
                return
            self._current_command = command
            threading.Thread(target=self._read_process_output, daemon=True).start()

            def _ui_started() -> None:
                self.agent_running = command == "agent"
                self.backend_state = "off"
                # Reinicia o relogio de heartbeat para nao marcar "congelado" no boot.
                self._last_agent_signal = time.monotonic()
                self._agent_frozen = False
                self._set_status(f"Executando: {command}")
                self._refresh_status_bar()

            self._run_on_ui(_ui_started)
        except Exception as exc:  # noqa: BLE001 - worker nao pode morrer em silencio
            self.output_queue.put(f"Erro ao preparar {command}: {exc}\n")
        finally:
            self._starting = False

    def stop_bot(self) -> None:
        # Parada manual: nao auto-reiniciar (distingue de uma queda inesperada).
        self._user_stopped = True
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self._set_status("Parando...")
            self._append_log("Execução interrompida.\n")
        else:
            self._set_status("Nada em execução")
        self.agent_running = False
        self._agent_frozen = False
        self._refresh_status_bar()

    def _read_process_output(self) -> None:
        assert self.process is not None
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self.output_queue.put(line)
        return_code = self.process.wait()
        self.output_queue.put(f"\nProcesso finalizou com código {return_code}.\n")
        self.output_queue.put("__AGENT_STOPPED__\n")
        self.output_queue.put("__STATUS__:Pronto\n")

    def _drain_output(self) -> None:
        while True:
            try:
                item = self.output_queue.get_nowait()
            except queue.Empty:
                break
            # Qualquer linha do subprocesso e sinal de vida (heartbeat ou progresso):
            # zera o cronometro de "congelado" e recupera se estava marcado.
            self._last_agent_signal = time.monotonic()
            if self._agent_frozen:
                self._agent_frozen = False
                self._refresh_status_bar()
            if item.startswith("__HEARTBEAT__"):
                continue  # so liveness; nao polui o log
            if item.startswith("__STATUS__:"):
                self._set_status(item.split(":", 1)[1].strip())
            elif item.startswith("__AGENT_STOPPED__"):
                self.agent_running = False
                self._refresh_status_bar()
                self._maybe_auto_restart()
            elif item.startswith("__SESSION_LOST__"):
                self._on_session_lost()
            elif item.startswith("__SESSION_OK__"):
                self._on_session_ok()
            else:
                self._scan_status_line(item)
                self._append_log(item)
        # Deteccao de congelamento: agente "rodando" mas sem nenhum sinal ha muito
        # tempo (o heartbeat em thread separada deveria bater a cada ~15s).
        if self.agent_running and not self._agent_frozen and self._last_agent_signal:
            threshold = float(
                _get(self.config_data, "automation.heartbeat_stale_seconds", 90.0) or 90.0
            )
            if time.monotonic() - self._last_agent_signal > threshold:
                self._agent_frozen = True
                self._refresh_status_bar()
        self.after(100, self._drain_output)

    def _on_session_lost(self) -> None:
        if self._session_lost:
            return
        self._session_lost = True
        self.backend_state = "err"
        self._refresh_status_bar()
        self._append_log(
            "⚠ Sessão com o servidor perdida (login revogado/expirado). O agente "
            "segue tentando devagar; se persistir, saia e entre de novo no app.\n"
        )
        try:
            messagebox.showwarning(
                "Sessão perdida",
                "A sessão com o servidor foi perdida (login revogado ou expirado).\n\n"
                "O agente continua tentando reconectar devagar. Se não voltar, "
                "saia e entre de novo no app.",
            )
        except Exception:
            pass

    def _on_session_ok(self) -> None:
        if not self._session_lost:
            return
        self._session_lost = False
        self.backend_state = "ok"
        self._refresh_status_bar()
        self._append_log("✓ Sessão com o servidor restabelecida.\n")

    def _maybe_auto_restart(self) -> None:
        """Reinicia o subprocesso do agente se ele caiu sem o usuario ter clicado
        Parar. Cap por janela para nao entrar em crash-loop."""
        if self._current_command != "agent" or self._user_stopped:
            return
        if not bool(_get(self.config_data, "automation.auto_restart_enabled", True)):
            return
        now = time.monotonic()
        window = float(
            _get(self.config_data, "automation.auto_restart_window_seconds", 600.0) or 600.0
        )
        cap = int(_get(self.config_data, "automation.auto_restart_max", 5) or 5)
        if now - self._restart_window_start > window:
            self._restart_window_start = now
            self._restart_count = 0
        if self._restart_count >= cap:
            self._append_log(
                f"Auto-restart pausado: {cap} reinícios em {int(window)}s. "
                "Verifique o erro acima e clique em Iniciar agente.\n"
            )
            return
        self._restart_count += 1
        delay = min(60.0, 5.0 * self._restart_count)
        self._append_log(
            f"Agente caiu inesperadamente; reiniciando em {int(delay)}s "
            f"(tentativa {self._restart_count}/{cap})…\n"
        )
        self.after(int(delay * 1000), lambda: self.start_bot("agent", _auto=True))

    def _scan_status_line(self, line: str) -> None:
        """Atualiza a barra de status a partir das mensagens do agente."""
        changed = False
        if "Login no backend realizado" in line:
            self.backend_state = "ok"
            changed = True
        elif "Nao foi possivel autenticar no backend" in line or "Falha ao enviar config.ini" in line:
            self.backend_state = "err"
            changed = True
        if "config.ini sincronizado" in line:
            stamp = datetime.now().strftime("%H:%M")
            match = re.search(r"(\d+)\s+criadas/atualizadas", line)
            count = f" ({match.group(1)} contas)" if match else ""
            self.lbl_sync.configure(
                text=f"Sync config.ini: {stamp}{count}", text_color=COLORS["success"]
            )
        if changed:
            self._refresh_status_bar()

    def _append_log(self, text: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_status(self, text: str) -> None:
        # Mensagem curta vai para o log; a barra mostra estados estruturados.
        self._append_log(f"[{datetime.now().strftime('%H:%M:%S')}] {text}\n")

    # ── system tray ──────────────────────────────────────────────────────────────
    def _init_tray(self) -> None:
        try:
            from .system_tray import AgentTray

            self._tray = AgentTray(self)
            self._tray.start()
        except Exception:
            self._tray = None  # pystray ausente: a GUI funciona normalmente sem tray.

    def show_window(self) -> None:
        self.after(0, self.deiconify)
        self.after(0, self.lift)

    def _on_close(self) -> None:
        if self.process and self.process.poll() is None:
            if not messagebox.askyesno("Sair", "O agente está em execução. Parar e sair?"):
                return
            try:
                self.process.terminate()
            except Exception:
                pass
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
        self.destroy()

    # ── diálogos de arquivo ──────────────────────────────────────────────────────
    def _browse_executable(self, path: str) -> None:
        filename = filedialog.askopenfilename(
            title="Escolha o executável do jogo",
            filetypes=[("Executáveis", "*.exe"), ("Todos os arquivos", "*.*")],
        )
        if filename:
            self.vars[path].set(filename)
            working_dir = self.vars.get("game.working_directory")
            if working_dir and not working_dir.get().strip():
                working_dir.set(str(Path(filename).parent))

    def _browse_file(self, path: str) -> None:
        filename = filedialog.askopenfilename(
            title="Escolha o config.ini do launcher",
            filetypes=[("config.ini", "config.ini"), ("Todos os arquivos", "*.*")],
        )
        if filename:
            self.vars[path].set(filename)

    def _browse_dir(self, path: str) -> None:
        dirname = filedialog.askdirectory(title="Escolha a pasta")
        if dirname:
            self.vars[path].set(dirname)


def main() -> None:
    app = RelogBotGui()
    app.mainloop()


if __name__ == "__main__":
    main()
