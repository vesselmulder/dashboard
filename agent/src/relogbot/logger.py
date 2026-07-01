from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from .paths import AGENT_DATA_DIR

# Logger dedicado ao usuario: o que aparece limpo no console/GUI. Tudo o mais
# (passos detalhados) vai apenas para o arquivo de log. Ver _ConsoleFilter.
USER_LOGGER_NAME = "relogbot.user"


def get_user_logger() -> logging.Logger:
    return logging.getLogger(USER_LOGGER_NAME)


class _ConsoleFilter(logging.Filter):
    """Deixa o console/GUI limpo: so passa o log do usuario e avisos/erros."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.name.startswith(USER_LOGGER_NAME) or record.levelno >= logging.WARNING


class _ConsoleFormatter(logging.Formatter):
    """Formato compacto para o console/GUI, SEM traceback (esse vai so para o arquivo).

    O traceback completo de um logger.exception() polui o log do usuario; aqui o erro
    aparece em UMA linha e o stack fica no arquivo detalhado."""

    def formatException(self, ei) -> str:  # noqa: ANN001 - assinatura do logging
        return ""

    def formatStack(self, stack_info: str) -> str:
        return ""


def _prune_old_logs(logs_dir: Path, keep: int = 30) -> None:
    """Cada execucao (inclusive cada run/inspect da GUI) cria um arquivo novo;
    sem poda a pasta cresce para sempre. Mantem os `keep` mais recentes — o nome
    carrega o timestamp, entao a ordem alfabetica e cronologica."""
    try:
        old = sorted(logs_dir.glob("relogbot_*.log"))[:-keep]
    except OSError:
        return
    for path in old:
        try:
            path.unlink()
        except OSError:
            pass  # em uso por outro processo (ex.: agente rodando em paralelo)


def setup_logger(debug: bool) -> logging.Logger:
    # Pasta estavel (sobrevive a updates do .exe e independe do cwd do subprocesso).
    logs_dir = AGENT_DATA_DIR / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    _prune_old_logs(logs_dir)

    logger = logging.getLogger("relogbot")
    # O arquivo sempre recebe DEBUG completo; o console e filtrado a parte.
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()
    logger.propagate = False

    # Arquivo: detalhado (data+ms+nivel+traceback completo) para diagnostico.
    file_formatter = logging.Formatter(
        fmt="%(asctime)s.%(msecs)03d %(levelname)-7s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # Console (capturado pela GUI): compacto (so HH:MM:SS, sem ms) e sem traceback.
    console_formatter = _ConsoleFormatter(
        fmt="[%(asctime)s] %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    # Console (capturado pela GUI): limpo. Mostra mensagens do usuario e WARNING+.
    console = logging.StreamHandler()
    console.setFormatter(console_formatter)
    console.setLevel(logging.DEBUG)
    console.addFilter(_ConsoleFilter())
    logger.addHandler(console)

    # Arquivo: detalhado (DEBUG), para o dono enviar quando precisar.
    log_file = logs_dir / f"relogbot_{datetime.now():%Y%m%d_%H%M%S}.log"
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(file_formatter)
    file_handler.setLevel(logging.DEBUG if debug else logging.INFO)
    logger.addHandler(file_handler)

    logger.debug("Log file: %s", log_file.resolve())
    return logger
