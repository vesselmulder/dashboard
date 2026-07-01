from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .memory_reader import MemoryReadError, ModuleInfo, ProcessInfo, iter_modules, iter_processes


@dataclass(frozen=True)
class LaunchedProcess:
    """Processo escolhido para automacao e se ele foi iniciado pela ferramenta."""

    pid: int
    exe_name: str
    started_by_tool: bool


class ProcessLauncher:
    """Localiza o processo do jogo ou inicia o executavel configurado."""

    def __init__(self, config: Any, logger: Any) -> None:
        self.config = config
        self.logger = logger
        # Pids do jogo que JÁ existiam quando o agente iniciou o seu cliente (ex.: o
        # cliente do usuário). wait_for_module_process os ignora ao escolher o
        # processo Unity, para não anexar ao cliente errado.
        self._exclude_pids: set[int] = set()

    def find_or_start(
        self, owned_pid: int | None = None, launch_new_if_missing: bool = False
    ) -> LaunchedProcess:
        """Usa processo existente quando possivel; caso contrario abre o .exe.

        Multi-cliente seguro: se `owned_pid` (o cliente que o agente abriu) ainda
        estiver vivo e for este jogo, reusa SÓ ele. Com `launch_new_if_missing`
        (modo dedicado do orquestrador), NUNCA anexa a um MEGAMU pré-existente que o
        agente não abriu (evita pegar o cliente do usuário) — sempre inicia o seu.
        """
        game_path = str(self.config.get("game.executable_path", "") or "")
        process_name = self.process_name()
        if not process_name:
            raise ValueError("Configure game.executable_path or game.process_name")

        # Reusa o cliente do agente (owned_pid) se ainda vivo.
        if owned_pid and self.is_process_alive(owned_pid, process_name):
            self.logger.info("Reusando o cliente do agente: pid=%s", owned_pid)
            return LaunchedProcess(owned_pid, process_name, started_by_tool=True)

        # Modo dedicado: não anexa a clientes que o agente não abriu (ex.: o do
        # usuário). Vai direto iniciar o próprio.
        if not launch_new_if_missing:
            existing = self.find_process(process_name)
            if existing:
                self.logger.info("Process already running: %s pid=%s", existing.exe_name, existing.pid)
                return LaunchedProcess(existing.pid, existing.exe_name, started_by_tool=False)

        if not game_path:
            raise ValueError("Process not running and game.executable_path is empty")

        executable = Path(game_path)
        if not executable.exists():
            raise FileNotFoundError(f"Game executable not found: {executable}")
        if not executable.is_file():
            raise FileNotFoundError(
                f"O caminho do jogo aponta para uma pasta, nao um arquivo: {executable}. "
                "Em 'Executavel do jogo (.exe)', selecione o arquivo .exe, nao a pasta."
            )

        args = [str(executable), *self.config.get("game.arguments", [])]
        working_directory = self.config.get("game.working_directory") or str(executable.parent)
        # Pids do jogo já existentes ANTES de iniciar (ex.: o cliente do usuário):
        # o nosso é o pid NOVO que aparecer, para não confundir com os dele.
        before_pids = {p.pid for p in self.find_processes(process_name)}
        self._exclude_pids = set(before_pids)  # wait_for_module_process ignora estes
        self.logger.info("Starting game: %s", executable)
        try:
            proc = subprocess.Popen(args, cwd=working_directory)
        except (PermissionError, OSError) as exc:
            # WinError 5 (Acesso negado) ocorre tipicamente quando o jogo/launcher
            # MEGAMU roda elevado (admin) e o Dashboard nao: CreateProcess para um
            # processo de integridade mais alta e negado. A correcao definitiva e
            # rodar o Dashboard como administrador (manifesto --uac-admin no build).
            raise PermissionError(
                f"Acesso negado ao abrir o jogo ({exc}). Rode o Dashboard como "
                "administrador (o jogo MEGAMU provavelmente esta elevado), confira o "
                "caminho do .exe e verifique o antivirus."
            ) from exc

        timeout = self.config.timeout("process_start_seconds")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                # O Popen pode ser de um launcher que sai após abrir o jogo; só é
                # erro se nenhum processo novo do jogo apareceu.
                pass
            # Prefere o pid do próprio Popen; senão, um pid NOVO (não pré-existente).
            candidates = self.find_processes(process_name)
            mine = next((p for p in candidates if p.pid == proc.pid), None)
            if mine is None:
                mine = next((p for p in candidates if p.pid not in before_pids), None)
            if mine:
                self.logger.info("Game process ready: pid=%s", mine.pid)
                return LaunchedProcess(mine.pid, mine.exe_name, started_by_tool=True)
            if proc.poll() is not None and not candidates:
                raise RuntimeError(f"Game process exited early with code {proc.returncode}")
            time.sleep(0.25)

        raise TimeoutError(f"Timed out waiting for process {process_name!r}")

    def process_name(self) -> str:
        """Resolve o nome do processo a partir da config ou do nome do .exe."""
        game_path = str(self.config.get("game.executable_path", "") or "")
        process_name = self.config.get("game.process_name")
        if not process_name and game_path:
            process_name = Path(game_path).name
        if not process_name:
            raise ValueError("Configure game.executable_path or game.process_name")
        return str(process_name)

    def wait_for_module_process(
        self,
        initial_pid: int,
        module_name: str,
        timeout: float,
    ) -> LaunchedProcess:
        """Espera o processo que realmente carregou GameAssembly.dll.

        Alguns launchers criam uma janela/processo inicial e depois transferem
        para o binario Unity real. O modulo GameAssembly.dll e o sinal de que
        encontramos o processo certo para leitura IL2CPP.
        """
        process_name = self.process_name()
        deadline = time.monotonic() + timeout
        last_log = 0.0

        while time.monotonic() < deadline:
            candidates = self.find_processes(process_name)
            # Ignora clientes pré-existentes (do usuário) se sobrar algum candidato
            # novo; assim não anexamos ao cliente errado num cenário multi-instância.
            filtered = [p for p in candidates if p.pid not in self._exclude_pids]
            if filtered:
                candidates = filtered
            candidates.sort(key=lambda item: 0 if item.pid == initial_pid else 1)
            for process in candidates:
                module = self.find_module(process.pid, module_name)
                if module:
                    self.logger.info(
                        "Game module ready: %s pid=%s %s base=0x%X",
                        process.exe_name,
                        process.pid,
                        module.name,
                        module.base_address,
                    )
                    return LaunchedProcess(
                        process.pid,
                        process.exe_name,
                        started_by_tool=process.pid == initial_pid,
                    )

            now = time.monotonic()
            if now - last_log >= 5:
                pids = ", ".join(str(item.pid) for item in candidates) or "none"
                self.logger.info(
                    "Waiting for %s to load in %s. Candidate pid(s): %s",
                    module_name,
                    process_name,
                    pids,
                )
                last_log = now
            time.sleep(0.5)

        raise TimeoutError(
            f"Timed out waiting for {module_name!r} in process {process_name!r}. "
            "If the launcher starts a different executable, fill game.process_name with that process name."
        )

    @staticmethod
    def is_process_alive(pid: int, process_name: str) -> bool:
        """True se `pid` ainda existe e é um processo deste jogo (não foi reciclado
        pelo Windows para outro programa)."""
        expected = process_name.lower()
        for process in iter_processes():
            if process.pid == pid:
                return process.exe_name.lower() == expected
        return False

    @staticmethod
    def find_process(process_name: str) -> ProcessInfo | None:
        processes = ProcessLauncher.find_processes(process_name)
        return processes[0] if processes else None

    @staticmethod
    def find_processes(process_name: str) -> list[ProcessInfo]:
        expected = process_name.lower()
        matches: list[ProcessInfo] = []
        for process in iter_processes():
            if process.exe_name.lower() == expected:
                matches.append(process)
        return matches

    @staticmethod
    def find_module(pid: int, module_name: str) -> ModuleInfo | None:
        try:
            for module in iter_modules(pid):
                if module.name.lower() == module_name.lower():
                    return module
        except MemoryReadError:
            return None
        return None
