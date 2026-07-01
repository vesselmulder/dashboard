"""Ícone na bandeja (system tray) do agente — opcional.

Depende de `pystray` + `Pillow`. Se `pystray` não estiver instalado, o import em
gui.py falha e a GUI segue funcionando normalmente sem o tray.

O ícone reflete o estado do agente (verde = rodando, cinza = parado) e o menu
permite Iniciar/Parar o agente e restaurar a janela. O ciclo do pystray roda numa
thread daemon; as ações chamam de volta a GUI pela main thread (via `after`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pystray
from PIL import Image, ImageDraw

if TYPE_CHECKING:  # evita ciclo de import em runtime
    from .gui import RelogBotGui


def _make_icon(running: bool) -> Image.Image:
    """Desenha um círculo verde (rodando) ou cinza (parado)."""
    size = 64
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    color = (16, 185, 129, 255) if running else (148, 163, 184, 255)
    draw.ellipse((8, 8, size - 8, size - 8), fill=color)
    return image


class AgentTray:
    """Encapsula o ícone pystray e o liga aos comandos da GUI."""

    def __init__(self, app: "RelogBotGui") -> None:
        self._app = app
        self._running = False
        self._icon = pystray.Icon(
            "dashboard",
            icon=_make_icon(False),
            title="Dashboard",
            menu=pystray.Menu(
                pystray.MenuItem("Abrir janela", self._on_show, default=True),
                pystray.MenuItem("Iniciar agente", self._on_start),
                pystray.MenuItem("Parar", self._on_stop),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Sair", self._on_quit),
            ),
        )

    def start(self) -> None:
        self._icon.run_detached()

    def stop(self) -> None:
        try:
            self._icon.stop()
        except Exception:
            pass

    def update(self, running: bool) -> None:
        """Chamado pela GUI quando o estado muda; atualiza o ícone e o título."""
        if running == self._running:
            return
        self._running = running
        self._icon.icon = _make_icon(running)
        self._icon.title = "Dashboard — rodando" if running else "Dashboard — parado"

    # ── callbacks do menu (rodam na thread do pystray) ───────────────────────────
    def _on_show(self, *_a) -> None:
        self._app.show_window()

    def _on_start(self, *_a) -> None:
        self._app.after(0, lambda: self._app.start_bot("agent"))

    def _on_stop(self, *_a) -> None:
        self._app.after(0, self._app.stop_bot)

    def _on_quit(self, *_a) -> None:
        self.stop()
        self._app.after(0, self._app._on_close)
