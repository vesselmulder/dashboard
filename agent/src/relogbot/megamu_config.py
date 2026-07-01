"""Localiza e le o config.ini do launcher MEGAMU.

O arquivo e JSON (apesar do nome .ini) com as contas salvas do launcher:
    {"accounts": {"login": "<key>"}, "accountsM": {"login": "<key_m>"}}
Nao ha senha aqui (so login + chaves) -- por isso a senha do relog vem do store
local (ver credentials.py). Usado para alimentar POST /agent/config.

O caminho pode vir do bloco backend.config_ini_path do config.json, da variavel
de ambiente MEGAMU_CONFIG_FILE, de um caminho memorizado ou de autodeteccao.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path

from .paths import data_file

logger = logging.getLogger(__name__)

CONFIG_PATH_FILE = data_file("megamu_config_path.txt")


def _valid_config_file(path: Path | str | None) -> Path | None:
    if not path:
        return None
    candidate = Path(path).expanduser()
    if candidate.is_file() and candidate.name.lower() == "config.ini":
        return candidate
    return None


def _looks_like_megamu_config(path: Path) -> bool:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return isinstance(data.get("accounts"), dict)
    except Exception:
        return False


def _saved_config_file() -> Path | None:
    try:
        return _valid_config_file(CONFIG_PATH_FILE.read_text(encoding="utf-8").strip())
    except Exception:
        return None


def _common_candidates(configured_path: str | None) -> list[Path]:
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    appdata = Path(os.environ.get("APPDATA", ""))
    program_data = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
    user = Path(os.environ.get("USERPROFILE", ""))
    program_files = [
        Path(p) for p in (
            os.environ.get("ProgramFiles", ""),
            os.environ.get("ProgramFiles(x86)", ""),
        ) if p
    ]

    candidates: list[Path] = []
    if configured_path:
        candidates.append(Path(configured_path).expanduser())
    env_path = os.environ.get("MEGAMU_CONFIG_FILE", "").strip()
    if env_path:
        candidates.append(Path(env_path))
    if saved := _saved_config_file():
        candidates.append(saved)

    candidates.extend([
        local / "Programs" / "MEGAMU" / "config.ini",
        local / "MEGAMU" / "config.ini",
        appdata / "MEGAMU" / "config.ini",
        program_data / "MEGAMU" / "config.ini",
        user / "Desktop" / "MEGAMU" / "config.ini",
        user / "Downloads" / "MEGAMU" / "config.ini",
        user / "Documents" / "MEGAMU" / "config.ini",
    ])
    for root in program_files:
        candidates.extend([
            root / "MEGAMU" / "config.ini",
            root / "MEGAMU Manager" / "config.ini",
        ])

    seen: set[str] = set()
    unique: list[Path] = []
    for path in candidates:
        key = str(path).lower()
        if key and key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def _search_roots() -> list[Path]:
    roots = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
        Path(os.environ.get("LOCALAPPDATA", "")),
        Path(os.environ.get("APPDATA", "")),
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")),
        Path(os.environ.get("USERPROFILE", "")) / "Desktop",
        Path(os.environ.get("USERPROFILE", "")) / "Downloads",
        Path(os.environ.get("USERPROFILE", "")) / "Documents",
    ]
    roots.extend(Path(p) for p in (
        os.environ.get("ProgramFiles", ""),
        os.environ.get("ProgramFiles(x86)", ""),
    ) if p)
    return [root for root in roots if root.exists()]


def _search_config_file(max_depth: int = 6) -> Path | None:
    skip_dirs = {
        "$recycle.bin", "__pycache__", "node_modules", ".git", "temp", "tmp",
        "cache", "caches", "microsoft", "packages", "python", "google",
    }
    for root in _search_roots():
        root_depth = len(root.parts)
        try:
            for current, dirs, files in os.walk(root):
                current_path = Path(current)
                depth = len(current_path.parts) - root_depth
                if depth > max_depth:
                    dirs[:] = []
                    continue
                dirs[:] = [d for d in dirs if d.lower() not in skip_dirs and not d.startswith(".")]
                if "config.ini" not in {f.lower() for f in files}:
                    continue
                if "megamu" not in str(current_path).lower():
                    continue
                candidate = current_path / "config.ini"
                if _looks_like_megamu_config(candidate):
                    return candidate
        except PermissionError:
            continue
        except Exception as e:
            logger.debug("Erro ao procurar config.ini em %s: %s", root, e)
    return None


def set_config_file(path: str | Path) -> Path:
    selected = _valid_config_file(path)
    if not selected:
        raise ValueError("Selecione um arquivo chamado config.ini.")
    if not _looks_like_megamu_config(selected):
        raise ValueError("O arquivo selecionado nao parece ser o config.ini do MEGAMU.")
    CONFIG_PATH_FILE.write_text(str(selected), encoding="utf-8")
    logger.info("config.ini do MEGAMU definido manualmente: %s", selected)
    return selected


def find_config_file(refresh: bool = False, configured_path: str | None = None) -> Path | None:
    if not refresh:
        saved = _saved_config_file()
        if saved:
            return saved
    for candidate in _common_candidates(configured_path):
        if _valid_config_file(candidate) and _looks_like_megamu_config(candidate):
            CONFIG_PATH_FILE.write_text(str(candidate), encoding="utf-8")
            return candidate
    found = _search_config_file()
    if found:
        CONFIG_PATH_FILE.write_text(str(found), encoding="utf-8")
    return found


# Nomes de .exe que NAO sao o launcher do jogo (instalador/updater/crash handler).
_LAUNCHER_EXE_SKIP_PREFIXES = ("unins", "update", "crash", "setup", "vcredist", "dxsetup")


def find_launcher_exe(configured_path: str | None = None) -> Path | None:
    """Tenta achar o .exe do launcher MEGAMU a partir do config.ini.

    O launcher fica na mesma pasta do config.ini (ou um nivel acima). Reusa a
    localizacao do config.ini (find_config_file) e procura um .exe plausivel:
    preferindo nomes que contenham 'mega' e ignorando instalador/updater/crash.
    Retorna None se nao houver um candidato claro.
    """
    config_file = find_config_file(refresh=False, configured_path=configured_path)
    if not config_file:
        return None

    search_dirs: list[Path] = []
    config_dir = config_file.parent
    for directory in (config_dir, config_dir.parent):
        if directory and directory.is_dir() and directory not in search_dirs:
            search_dirs.append(directory)

    def _candidates(directory: Path) -> list[Path]:
        try:
            exes = [p for p in directory.glob("*.exe") if p.is_file()]
        except OSError:
            return []
        usable = [
            p for p in exes
            if not p.stem.lower().startswith(_LAUNCHER_EXE_SKIP_PREFIXES)
        ]
        # Prefere nomes com 'mega'; mantem o resto como fallback estavel (ordem alfabetica).
        usable.sort(key=lambda p: (0 if "mega" in p.stem.lower() else 1, p.name.lower()))
        return usable

    for directory in search_dirs:
        candidates = _candidates(directory)
        if candidates:
            return candidates[0]
    return None


def config_status(configured_path: str | None = None) -> dict[str, str | bool]:
    path = find_config_file(refresh=False, configured_path=configured_path)
    if path:
        return {"found": True, "path": str(path)}
    return {"found": False, "path": ""}


def config_signature(configured_path: str | None = None) -> tuple[str, str] | None:
    """Assinatura estavel do arquivo para evitar re-sync quando nada mudou."""
    path = find_config_file(refresh=False, configured_path=configured_path)
    if not path:
        return None
    try:
        stat = path.stat()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception as e:
        logger.debug("Erro ao calcular assinatura do config.ini em %s: %s", path, e)
        return None
    return f"{path}|{stat.st_size}|{stat.st_mtime_ns}|{digest}", str(path)


def read_config(configured_path: str | None = None) -> dict[str, dict]:
    """Le o config.ini (JSON) e retorna {login_lower: {"key", "key_m"}}."""
    config_file = find_config_file(refresh=False, configured_path=configured_path)
    if not config_file:
        logger.warning(
            "config.ini do MEGAMU nao encontrado. Defina backend.config_ini_path "
            "no config.json ou a variavel MEGAMU_CONFIG_FILE."
        )
        return {}
    try:
        with open(config_file, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        logger.error("Erro ao ler config.ini em %s: %s", config_file, e)
        return {}

    accounts: dict = data.get("accounts", {})
    accounts_m: dict = data.get("accountsM", {})

    result: dict[str, dict] = {}
    for login, key in accounts.items():
        result[login.lower()] = {"key": key, "key_m": accounts_m.get(login, "")}

    logger.info("config.ini lido em %s: %d contas encontradas.", config_file, len(result))
    return result
