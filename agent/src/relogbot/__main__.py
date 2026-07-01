from __future__ import annotations

import argparse
import sys

from . import credentials
from .config_manager import ConfigManager
from .logger import setup_logger
from .login_automation import LoginAutomation
from .relog_orchestrator import RelogOrchestrator


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="relogbot")
    parser.add_argument("--config", default="config.json", help="Caminho do config.json")
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=["run", "inspect", "agent", "creds", "push-rvas", "getpos", "getzen", "moveto", "cmdmove", "partytest"],
        help=(
            "run: fluxo de login de 1 conta; inspect: so le estado/listas; "
            "agent: liga ao backend e reloga offattacks vencidos; "
            "creds: gerencia senhas locais (creds add|list|remove); "
            "push-rvas: publica os RVAs IL2CPP locais no backend (admin); "
            "getpos: imprime mapa (WorldIndex) + posicao (x,y) do cliente em execucao; "
            "getzen: imprime os candidatos de ZEN do inventario (calibracao, so leitura); "
            "moveto <x> <y>: anda ate a coordenada por memoria; "
            "cmdmove <token> [--rva 0x..]: testa a troca de mapa por memoria (/move); "
            "partytest [<nick>] [--leave]: lista vizinhos e testa DAR PT (pacote off-thread)"
        ),
    )
    parser.add_argument(
        "creds_action", nargs="?",
        help="Acao do creds (add|list|remove); no run, o login da conta; no moveto, o X do alvo",
    )
    parser.add_argument("login", nargs="?", help="Login da conta (creds add/remove); no moveto, o Y do alvo")
    parser.add_argument("--from", dest="from_path", help="Arquivo config.json de origem dos RVAs (push-rvas)")
    parser.add_argument("--dry-run", action="store_true", help="So imprime os RVAs, sem enviar (push-rvas)")
    parser.add_argument(
        "--method", default="Move.AutoMoveToCoord",
        help="moveto: alias do metodo de movimento (memory.method_rvas). Padrao Move.AutoMoveToCoord "
             "(LocalCharacterBody auto-move FBEGPANMKBC(Coord,int,bool)).",
    )
    parser.add_argument("--rva", default=None,
                        help="cmdmove/partytest: RVA (hex, ex.: 0xEA81B0) do metodo a TESTAR nesta sessao")
    parser.add_argument("--leave", action="store_true",
                        help="partytest: em vez de dar PT, testa SAIR da party atual.")
    parser.add_argument("--distance", type=int, default=1, help="moveto: tiles de tolerancia para considerar 'chegou'")
    parser.add_argument("--timeout", type=float, default=90.0, help="moveto: tempo max (s) esperando chegar")
    parser.add_argument("--autotype", type=int, default=0,
                        help="moveto/auto-move: valor do arg 'type' (AutoMoveType). Varra se nao engatar.")
    parser.add_argument("--helper", type=int, default=0, choices=[0, 1],
                        help="moveto/auto-move: valor do arg 'helper' (AutoMoveHelper) (0|1).")
    parser.add_argument("--follow", default=None,
                        help="moveto: testa o FOLLOW simulado seguindo o Body com este NOME (R&D).")
    parser.add_argument(
        "--headless", action="store_true",
        help="Forca o modo sem monitor (input por mensagens) so nesta execucao, sem alterar o config.json",
    )
    parser.add_argument(
        "--memory-ui", action="store_true",
        help="Forca o modo sem monitor por MEMORIA (IL2CPP) so nesta execucao, sem alterar o config.json",
    )
    return parser


def _run_creds(action: str | None, login: str | None) -> int:
    """Gestao minima do store local de senhas, sem dependencia de GUI."""
    if action not in (None, "add", "list", "remove"):
        print(f"Acao desconhecida: {action!r}. Use: creds add|list|remove")
        return 2
    if action is None or action == "list":
        logins = credentials.list_logins()
        if not logins:
            print("Nenhuma conta cadastrada.")
        else:
            print(f"{len(logins)} conta(s) cadastrada(s):")
            for name in logins:
                print(f"  - {name}")
        return 0
    if action == "add":
        if not login:
            print("Uso: relogbot creds add <login>")
            return 2
        import getpass
        senha = getpass.getpass(f"Senha de '{login}': ")
        if not senha:
            print("Senha vazia -- nada salvo.")
            return 2
        credentials.set_password(login, senha)
        print(f"Senha salva para '{login.lower()}'.")
        return 0
    if action == "remove":
        if not login:
            print("Uso: relogbot creds remove <login>")
            return 2
        credentials.remove(login)
        print(f"'{login.lower()}' removido.")
        return 0
    return 2


def main(argv: list[str] | None = None) -> int:
    # A GUI captura o stdout deste subprocesso como UTF-8. Sem forcar UTF-8 aqui, o
    # Python escreveria no code page do Windows (cp1252 em PT-BR) e a GUI mostraria
    # mojibake (acentos quebrados, "->"/"..." virando lixo). Conserta TODA a saida
    # (logging + marcadores print). Guardado: em ambiente sem console pode falhar.
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    args = build_parser().parse_args(argv)

    if args.command == "creds":
        return _run_creds(args.creds_action, args.login)

    config = ConfigManager.load(args.config)
    if args.headless:
        # Override só em memória: nada é gravado no config.json.
        config.data.setdefault("input", {}).setdefault("headless", {})["enabled"] = True
    if args.memory_ui:
        config.data.setdefault("input", {}).setdefault("memory_ui", {})["enabled"] = True
    logger = setup_logger(debug=config.debug)

    # Build de diagnóstico: grava o ambiente da máquina no log (nunca lança).
    from .diagnostics import log_environment_snapshot
    log_environment_snapshot(logger, args.config, config.data)

    if args.command == "push-rvas":
        from .rvas_publish import publish_rvas
        return publish_rvas(config, source_path=args.from_path, dry_run=args.dry_run)

    if args.command == "agent":
        return RelogOrchestrator(config=config, logger=logger).run()

    if args.command == "getpos":
        # Só leitura: anexa ao cliente e imprime a posição (x, y).
        return LoginAutomation(config=config, logger=logger).read_position()

    if args.command == "getzen":
        # Só leitura: anexa ao cliente e imprime os candidatos de ZEN (calibração).
        return LoginAutomation(config=config, logger=logger).read_zen()

    if args.command == "moveto":
        # Movimento por memória precisa de escrita + chamadas remotas: liga só nesta
        # sessão (nada gravado no config.json), igual ao --memory-ui.
        target_x, target_y = 0, 0
        if args.follow:
            # Modo follow: x/y são opcionais (seguimos um Body pelo nome).
            try:
                target_x = int(args.creds_action) if args.creds_action is not None else 0
                target_y = int(args.login) if args.login is not None else 0
            except ValueError:
                target_x, target_y = 0, 0
        else:
            if args.creds_action is None or args.login is None:
                print("Uso: relogbot moveto <x> <y> [--method ...] | moveto --follow <nome>")
                return 2
            try:
                target_x = int(args.creds_action)
                target_y = int(args.login)
            except ValueError:
                print("X e Y do moveto devem ser inteiros. Ex.: relogbot moveto 120 130")
                return 2
        memory = config.data.setdefault("memory", {})
        memory["allow_write"] = True
        memory["allow_remote_calls"] = True
        return LoginAutomation(config=config, logger=logger).move_to(
            target_x, target_y,
            method=args.method,
            distance=args.distance, timeout_s=args.timeout,
            auto_type=args.autotype, auto_helper=bool(args.helper),
            follow_name=args.follow,
        )

    if args.command == "cmdmove":
        # Testa a troca de mapa por memória (/move do CommandManager). Precisa de
        # escrita + chamadas remotas (igual ao moveto); nada gravado no config.json.
        token = args.creds_action
        if not token:
            print("Uso: relogbot cmdmove <token> [--rva 0xEA81B0]  (ex.: cmdmove atlans)")
            return 2
        rva = None
        if args.rva:
            try:
                rva = int(str(args.rva), 16) if str(args.rva).lower().startswith("0x") else int(args.rva)
            except ValueError:
                print(f"--rva inválido: {args.rva!r} (use hex, ex.: 0xEA81B0)")
                return 2
        memory = config.data.setdefault("memory", {})
        memory["allow_write"] = True
        memory["allow_remote_calls"] = True
        return LoginAutomation(config=config, logger=logger).cmd_move(token, rva=rva)

    if args.command == "partytest":
        # Lista vizinhos e testa o DAR PT (pacote off-thread). Precisa de escrita +
        # chamadas remotas (igual ao cmdmove); nada gravado no config.json.
        memory = config.data.setdefault("memory", {})
        memory["allow_write"] = True
        memory["allow_remote_calls"] = True
        return LoginAutomation(config=config, logger=logger).cmd_partytest(
            args.creds_action, leave=args.leave,
        )

    if args.command == "run" and args.creds_action:
        # `run <conta>`: testa o login dessa conta; a senha vem do store local
        # (DPAPI), igual ao fluxo do agente — nada e gravado no config.json.
        account = config.data.setdefault("account", {})
        account["username"] = args.creds_action
        account["password"] = ""

    automation = LoginAutomation(config=config, logger=logger)
    if args.command == "inspect":
        return automation.inspect()
    return automation.run()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
