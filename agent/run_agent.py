"""Ponto de entrada do Dashboard - Agente (Dashboard.exe).

Sem argumentos (ou `gui`), abre a interface grafica (tela de login -> abas). Os
demais comandos vao para a CLI (uteis em dev/headless ou disparados pela propria
GUI como subprocesso):
  Dashboard              -> abre a GUI
  Dashboard agent        -> liga ao backend e reloga offattacks vencidos
  Dashboard creds add L  -> cadastra a senha local de uma conta
  Dashboard creds list   -> lista contas com senha cadastrada
  Dashboard run | inspect-> fluxo de 1 conta / diagnostico (dev)
"""

import sys


def _run() -> int:
    args = sys.argv[1:]
    if not args or args[0] == "gui":
        from src.relogbot.gui import main as gui_main

        gui_main()
        return 0
    from src.relogbot.__main__ import main

    return main(args)


if __name__ == "__main__":
    raise SystemExit(_run())
