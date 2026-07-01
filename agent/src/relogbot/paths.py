"""Diretorio de dados local do agente (%LOCALAPPDATA%\\Dashboard).

Guarda token de sessao, senhas das contas e o caminho memorizado do config.ini.
Separado da pasta do executavel para sobreviver a atualizacoes do .exe.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
AGENT_DATA_DIR = APP_DATA_DIR / "Dashboard"
AGENT_DATA_DIR.mkdir(parents=True, exist_ok=True)


def executable_dir() -> Path:
    """Pasta do .exe (quando empacotado) ou do pacote em desenvolvimento."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bundled_dir() -> Path:
    """Pasta de recursos embutidos pelo PyInstaller (sys._MEIPASS)."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def data_file(name: str) -> Path:
    return AGENT_DATA_DIR / name


def bundled_file(name: str) -> Path:
    return bundled_dir() / name
