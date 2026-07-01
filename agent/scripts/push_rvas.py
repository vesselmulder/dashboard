#!/usr/bin/env python
"""Publica os RVAs IL2CPP locais no backend (PUT /admin/agent-rvas).

Atalho para quem roda do código-fonte. Equivale a `python run_agent.py push-rvas`.
A máquina do dono que já funciona tem os RVAs corretos no config.json; publicá-los
faz todos os agentes passarem a usá-los, sem reembarcar o .exe.

Uso:
    python scripts/push_rvas.py                  # publica o config.json local
    python scripts/push_rvas.py --dry-run        # só imprime os RVAs
    python scripts/push_rvas.py --config X.json  # usa outro config como base/sessão
    python scripts/push_rvas.py --from Y.json    # lê os RVAs de outro arquivo
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Permite rodar de qualquer lugar: garante 'agent/' no sys.path (para 'src.relogbot').
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.relogbot.config_manager import ConfigManager  # noqa: E402
from src.relogbot.rvas_publish import publish_rvas  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(prog="push_rvas")
    parser.add_argument("--config", default=str(ROOT / "config.json"), help="config.json base (sessão/URL)")
    parser.add_argument("--from", dest="from_path", help="Arquivo config.json de origem dos RVAs")
    parser.add_argument("--dry-run", action="store_true", help="Só imprime os RVAs, sem enviar")
    args = parser.parse_args()

    config = ConfigManager.load(args.config)
    return publish_rvas(config, source_path=args.from_path, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
