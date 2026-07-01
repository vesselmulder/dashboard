from __future__ import annotations

import ctypes
import random
import time
from ctypes import wintypes
from typing import Any

from .humanize import Humanizer
from .window_controller import POINT, WindowController


# Camada de input. Existem dois caminhos:
# 1) SendInput: move/clica/digita como se fosse teclado/mouse real.
# 2) Window-message: envia mensagens para o HWND sem mexer o cursor fisico.
# O fluxo principal usa SendInput para campos e botoes normais, e tenta
# window-message primeiro na lista de contas para incomodar menos o usuario.

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_WHEEL = 0x0800

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_CONTROL = 0x11
VK_A = 0x41
VK_END = 0x23
VK_HOME = 0x24

# Teclas do bloco de navegacao: HOME, END, PageUp/Down, setas, Insert, Delete.
# Precisam da flag KEYEVENTF_EXTENDEDKEY, senao o Windows envia a variante do
# numpad e o jogo nao reconhece (ex.: o Helper, ligado pelo HOME dedicado).
EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E}

ULONG_PTR = ctypes.c_ulonglong


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", INPUT_UNION)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT


class InputController:
    def __init__(self, config: Any, logger: Any, window: WindowController) -> None:
        self.config = config
        self.logger = logger
        self.window = window
        self.human = Humanizer(config)
        # Modo sem monitor: todos os métodos públicos roteiam para o caminho por
        # mensagens (PostMessage) — sem cursor físico nem foreground. A humanização
        # (trajeto, jitter, tempos) é reproduzida nas mensagens.
        self.headless = bool(config.get("input.headless.enabled", False))
        self.keyboard_messages = self.headless and bool(
            config.get("input.headless.keyboard_messages", True)
        )
        # Posição lógica do "cursor por mensagens" (coords cliente), para o trajeto
        # humanizado de WM_MOUSEMOVE começar de onde o último input parou.
        self._msg_pos: tuple[int, int] | None = None

    def click_design(
        self,
        point: list[int] | tuple[int, int],
        label: str = "point",
        hitbox: list[float] | tuple[float, float] | None = None,
    ) -> None:
        """Clique fisico: converte 1280x720 -> cliente -> tela e usa SendInput.

        Com humanizacao ligada, sorteia o ponto dentro da area clicavel do alvo
        (hitbox explicito > input.click_hitboxes[label] > click_jitter_px), move o
        cursor em trajeto humano e faz uma micro-pausa de reacao antes de clicar.
        """
        if self.headless:
            self.click_design_message(point, label, hitbox)
            return
        self.window.bring_to_front()
        dx, dy = self.human.click_offset(label, hitbox)
        client_x, client_y = self.window.design_to_client(
            float(point[0]) + dx, float(point[1]) + dy
        )
        screen_x, screen_y = self.window.client_to_screen(client_x, client_y)
        self.logger.debug(
            "Click %s design=(%s,%s) offset=(%.1f,%.1f) client=(%s,%s) screen=(%s,%s)",
            label,
            point[0],
            point[1],
            dx,
            dy,
            client_x,
            client_y,
            screen_x,
            screen_y,
        )
        self._move_cursor(screen_x, screen_y)
        self.human.sleep_reaction()  # tempo de "reacao" antes de apertar
        self._send_mouse(MOUSEEVENTF_LEFTDOWN)
        time.sleep(random.uniform(0.03, 0.09))  # tempo natural entre press e release
        self._send_mouse(MOUSEEVENTF_LEFTUP)
        self.human.sleep(float(self.config.get("input.click_delay_seconds", 0.15)))

    def move_design(self, point: list[int] | tuple[int, int], label: str = "point") -> None:
        """Move o mouse fisico para uma coordenada sem clicar."""
        if self.headless:
            self.move_design_message(point, label)
            return
        self.window.bring_to_front()
        client_x, client_y = self.window.design_to_client(float(point[0]), float(point[1]))
        screen_x, screen_y = self.window.client_to_screen(client_x, client_y)
        self.logger.info(
            "Mouse move %s design=(%s,%s) client=(%s,%s)",
            label,
            point[0],
            point[1],
            client_x,
            client_y,
        )
        self._move_cursor(screen_x, screen_y)
        time.sleep(0.05)

    # ── movimento humano ─────────────────────────────────────────────────────────
    @staticmethod
    def _cursor_pos() -> tuple[int, int] | None:
        pt = POINT()
        if not user32.GetCursorPos(ctypes.byref(pt)):
            return None
        return int(pt.x), int(pt.y)

    def _move_cursor(self, screen_x: int, screen_y: int) -> None:
        """Move o cursor ate (screen_x, screen_y). Humano (em passos com leve curva e
        velocidade variavel) quando input.human_mouse; senao teleporta."""
        if not bool(self.config.get("input.human_mouse", True)):
            user32.SetCursorPos(screen_x, screen_y)
            return
        start = self._cursor_pos()
        if start is None:
            user32.SetCursorPos(screen_x, screen_y)
            return
        sx, sy = start
        dx, dy = screen_x - sx, screen_y - sy
        dist = (dx * dx + dy * dy) ** 0.5
        if dist < 3:
            user32.SetCursorPos(screen_x, screen_y)
            return
        # Mais passos para trajetos longos; trajeto rapido mas nao instantaneo.
        steps = max(6, min(40, int(dist / 18)))
        # Duracao do trajeto tambem varia a cada movimento (nao so a cadencia interna).
        duration = self.human.delay(
            float(self.config.get("input.human_move_duration_seconds", 0.18) or 0.18)
        )
        # Curvatura: deslocamento perpendicular maximo no meio do trajeto.
        jitter_design = float(self.config.get("input.human_move_jitter_px", 3) or 0)
        # converte jitter de design px para tela (aprox, pela largura do cliente)
        try:
            cw, _ = self.window.refresh_client_size()
            dw = float(self.config.get("input.design_width", 1280) or 1280)
            jitter_amp = jitter_design * (cw / dw) if dw else jitter_design
        except Exception:  # noqa: BLE001
            jitter_amp = jitter_design
        nx, ny = (-dy / dist, dx / dist)  # vetor perpendicular unitario
        curve = random.uniform(-jitter_amp, jitter_amp)
        for i in range(1, steps + 1):
            t = i / steps
            ease = t * t * (3 - 2 * t)  # smoothstep (acelera e desacelera)
            bump = (1.0 - abs(2 * t - 1)) * curve  # zero nas pontas, maximo no meio
            x = sx + dx * ease + nx * bump
            y = sy + dy * ease + ny * bump
            user32.SetCursorPos(int(round(x)), int(round(y)))
            time.sleep(max(0.004, (duration / steps) * random.uniform(0.6, 1.4)))
        user32.SetCursorPos(screen_x, screen_y)  # garante o ponto final exato

    def click_design_message(
        self,
        point: list[int] | tuple[int, int],
        label: str = "point",
        hitbox: list[float] | tuple[float, float] | None = None,
    ) -> None:
        """Clique por mensagem no HWND, sem mover o ponteiro do mouse.

        Humanizado igual ao clique fisico: sorteia o ponto dentro do hitbox do
        alvo, envia um trajeto de WM_MOUSEMOVE ate ele, micro-pausa de reacao e
        gap natural entre DOWN e UP. Para o jogo, as mensagens sao as mesmas que
        um mouse real geraria.
        """
        self.window.bring_to_front()
        dx, dy = self.human.click_offset(label, hitbox)
        client_x, client_y = self.window.design_to_client(
            float(point[0]) + dx, float(point[1]) + dy
        )
        self.logger.info(
            "Window-message click %s design=(%s,%s) offset=(%.1f,%.1f) client=(%s,%s)",
            label,
            point[0],
            point[1],
            dx,
            dy,
            client_x,
            client_y,
        )
        self._post_move_path(client_x, client_y)
        self.human.sleep_reaction()  # tempo de "reacao" antes de apertar
        self.window.post_mouse_down_client(client_x, client_y)
        time.sleep(random.uniform(0.03, 0.09))  # tempo natural entre press e release
        self.window.post_mouse_up_client(client_x, client_y)
        self.human.sleep(float(self.config.get("input.click_delay_seconds", 0.15)))

    def _post_move_path(self, client_x: int, client_y: int) -> None:
        """Trajeto humano por mensagens: mesma curva/cadencia de _move_cursor, mas
        em WM_MOUSEMOVE no HWND (nao depende do cursor fisico nem de display)."""
        start = self._msg_pos
        self._msg_pos = (client_x, client_y)
        if not bool(self.config.get("input.human_mouse", True)) or start is None:
            self.window.post_move_client(client_x, client_y)
            time.sleep(0.02)
            return
        sx, sy = start
        dx, dy = client_x - sx, client_y - sy
        dist = (dx * dx + dy * dy) ** 0.5
        if dist < 3:
            self.window.post_move_client(client_x, client_y)
            time.sleep(0.02)
            return
        steps = max(6, min(40, int(dist / 18)))
        duration = self.human.delay(
            float(self.config.get("input.human_move_duration_seconds", 0.18) or 0.18)
        )
        jitter_design = float(self.config.get("input.human_move_jitter_px", 3) or 0)
        try:
            cw, _ = self.window.refresh_client_size()
            dw = float(self.config.get("input.design_width", 1280) or 1280)
            jitter_amp = jitter_design * (cw / dw) if dw else jitter_design
        except Exception:  # noqa: BLE001
            jitter_amp = jitter_design
        nx, ny = (-dy / dist, dx / dist)  # vetor perpendicular unitario
        curve = random.uniform(-jitter_amp, jitter_amp)
        for i in range(1, steps + 1):
            t = i / steps
            ease = t * t * (3 - 2 * t)  # smoothstep (acelera e desacelera)
            bump = (1.0 - abs(2 * t - 1)) * curve  # zero nas pontas, maximo no meio
            x = sx + dx * ease + nx * bump
            y = sy + dy * ease + ny * bump
            self.window.post_move_client(int(round(x)), int(round(y)))
            time.sleep(max(0.004, (duration / steps) * random.uniform(0.6, 1.4)))
        self.window.post_move_client(client_x, client_y)  # garante o ponto final exato

    def move_design_message(
        self, point: list[int] | tuple[int, int], label: str = "point"
    ) -> None:
        """Move logico por mensagem no HWND, sem clicar e sem mover o cursor."""
        self.window.bring_to_front()
        client_x, client_y = self.window.design_to_client(float(point[0]), float(point[1]))
        self.logger.info(
            "Window-message move %s design=(%s,%s) client=(%s,%s)",
            label,
            point[0],
            point[1],
            client_x,
            client_y,
        )
        self.window.post_move_client(client_x, client_y)
        self._msg_pos = (client_x, client_y)
        time.sleep(0.05)

    def wheel_design(
        self,
        point: list[int] | tuple[int, int],
        notches: int,
        label: str = "wheel",
    ) -> None:
        """Scroll fisico. Usado como fallback se PostMessage nao afetar a UI."""
        if self.headless:
            self.wheel_design_message(point, notches, label)
            return
        self.window.bring_to_front()
        client_x, client_y = self.window.design_to_client(float(point[0]), float(point[1]))
        screen_x, screen_y = self.window.client_to_screen(client_x, client_y)
        delta = int(notches) * 120
        self.logger.info("Mouse wheel %s at client=(%s,%s) delta=%s", label, client_x, client_y, delta)
        user32.SetCursorPos(screen_x, screen_y)
        self._send_mouse(MOUSEEVENTF_WHEEL, mouse_data=delta)
        self.human.sleep(0.02)

    def wheel_design_message(
        self,
        point: list[int] | tuple[int, int],
        notches: int,
        label: str = "wheel",
    ) -> None:
        """Scroll por mensagem no HWND, preferido para a lista de contas."""
        self.window.bring_to_front()
        client_x, client_y = self.window.design_to_client(float(point[0]), float(point[1]))
        delta = int(notches) * 120
        self.logger.info(
            "Window-message wheel %s at client=(%s,%s) delta=%s",
            label,
            client_x,
            client_y,
            delta,
        )
        self.window.post_wheel_client(client_x, client_y, delta)
        self.human.sleep(0.15)

    def drag_design(
        self,
        start: list[int] | tuple[int, int],
        end: list[int] | tuple[int, int],
        duration_seconds: float = 0.45,
        steps: int = 18,
        label: str = "drag",
    ) -> None:
        """Arrasto fisico com passos intermediarios para parecer um gesto real."""
        if self.headless:
            self.drag_design_message(start, end, duration_seconds, steps, label)
            return
        self.window.bring_to_front()
        sx, sy = self.window.design_to_client(float(start[0]), float(start[1]))
        ex, ey = self.window.design_to_client(float(end[0]), float(end[1]))
        ssx, ssy = self.window.client_to_screen(sx, sy)
        esx, esy = self.window.client_to_screen(ex, ey)
        self.logger.info(
            "Mouse drag %s client=(%s,%s)->(%s,%s)",
            label,
            sx,
            sy,
            ex,
            ey,
        )
        user32.SetCursorPos(ssx, ssy)
        time.sleep(0.05)
        self._send_mouse(MOUSEEVENTF_LEFTDOWN)
        steps = max(2, int(steps))
        delay = max(0.01, float(duration_seconds) / steps)
        for index in range(1, steps + 1):
            t = index / steps
            x = round(ssx + (esx - ssx) * t)
            y = round(ssy + (esy - ssy) * t)
            user32.SetCursorPos(x, y)
            self._send_mouse(MOUSEEVENTF_MOVE)
            time.sleep(delay)
        self._send_mouse(MOUSEEVENTF_LEFTUP)
        time.sleep(0.15)

    def drag_design_message(
        self,
        start: list[int] | tuple[int, int],
        end: list[int] | tuple[int, int],
        duration_seconds: float = 0.45,
        steps: int = 18,
        label: str = "drag",
    ) -> None:
        """Arrasto por mensagem no HWND, usado antes do fallback fisico."""
        self.window.bring_to_front()
        sx, sy = self.window.design_to_client(float(start[0]), float(start[1]))
        ex, ey = self.window.design_to_client(float(end[0]), float(end[1]))
        self.logger.info(
            "Window-message drag %s client=(%s,%s)->(%s,%s)",
            label,
            sx,
            sy,
            ex,
            ey,
        )
        self.window.post_drag_client(sx, sy, ex, ey, duration_seconds, steps)
        time.sleep(0.15)

    def type_text(self, text: str) -> None:
        """Digita texto por eventos Unicode para preservar usuario/senha reais.

        O humanizer so varia o TEMPO entre teclas (cadencia natural, com pausas
        ocasionais) — os caracteres enviados sao exatamente os de `text`.
        """
        delays = self.human.keystroke_delays(text)
        for char, gap in zip(text, delays):
            code = ord(char)
            if code > 0xFFFF:
                raise ValueError("SendInput unicode path only supports BMP characters")
            if self.keyboard_messages:
                # WM_CHAR direto no HWND: nao depende de foreground nem de display.
                self.window.post_char_client(code)
            else:
                self._send_key_unicode(code, key_up=False)
                self._send_key_unicode(code, key_up=True)
            time.sleep(gap)

    def clear_field(self) -> None:
        """Seleciona tudo e apaga o campo que esta focado."""
        if self.keyboard_messages:
            # Combinações (Ctrl+A) via mensagens são pouco confiáveis: o estado do
            # Ctrl não acompanha o WM_KEYDOWN postado. Vai para o fim do campo e
            # apaga caractere a caractere (campos de login/senha são curtos).
            self.window.post_key_client(VK_END)
            time.sleep(0.05)
            for _ in range(48):
                self.window.post_key_client(VK_BACK)
                time.sleep(0.01)
            time.sleep(0.05)
            return
        self.hotkey(VK_CONTROL, VK_A)
        self.key_press(VK_BACK)

    def key_press(self, vk: int, hold_seconds: float = 0.0) -> None:
        # hold_seconds > 0 mantem a tecla pressionada por alguns ms: hotkeys lidos
        # por polling de frame (ex.: o HOME do Helper) podem perder um down+up
        # instantaneo. Enter/Tab usam hold=0 (mensagem enfileirada, nao precisa).
        if self.keyboard_messages:
            self.window.post_key_client(vk, hold_seconds=hold_seconds)
            time.sleep(0.05)
            return
        self._send_key_vk(vk, key_up=False)
        if hold_seconds and hold_seconds > 0:
            time.sleep(float(hold_seconds))
        self._send_key_vk(vk, key_up=True)
        time.sleep(0.05)

    def hotkey(self, modifier_vk: int, key_vk: int) -> None:
        self._send_key_vk(modifier_vk, key_up=False)
        self._send_key_vk(key_vk, key_up=False)
        self._send_key_vk(key_vk, key_up=True)
        self._send_key_vk(modifier_vk, key_up=True)
        time.sleep(0.05)

    def press_enter(self) -> None:
        self.key_press(VK_RETURN)

    def press_home(self, hold_seconds: float = 0.0) -> None:
        self.key_press(VK_HOME, hold_seconds=hold_seconds)

    def press_end(self) -> None:
        self.key_press(VK_END)

    def press_tab(self) -> None:
        self.key_press(VK_TAB)

    def _send_mouse(self, flags: int, mouse_data: int = 0) -> None:
        """Empacota um evento MOUSEINPUT e entrega para SendInput."""
        entry = INPUT(type=INPUT_MOUSE)
        entry.union.mi = MOUSEINPUT(0, 0, mouse_data & 0xFFFFFFFF, flags, 0, 0)
        self._send_input(entry)

    def _send_key_vk(self, vk: int, key_up: bool) -> None:
        """Envia tecla virtual como Enter, Home, End, Ctrl+A."""
        flags = KEYEVENTF_KEYUP if key_up else 0
        if vk in EXTENDED_VKS:
            flags |= KEYEVENTF_EXTENDEDKEY
        scan = user32.MapVirtualKeyW(vk, 0)
        entry = INPUT(type=INPUT_KEYBOARD)
        entry.union.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
        self._send_input(entry)

    def _send_key_unicode(self, codepoint: int, key_up: bool) -> None:
        """Envia um caractere Unicode; nao depende do layout do teclado."""
        flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if key_up else 0)
        entry = INPUT(type=INPUT_KEYBOARD)
        entry.union.ki = KEYBDINPUT(0, codepoint, flags, 0, 0)
        self._send_input(entry)

    @staticmethod
    def _send_input(entry: INPUT) -> None:
        """Chama SendInput e falha alto se o Windows recusar o evento."""
        sent = user32.SendInput(1, ctypes.byref(entry), ctypes.sizeof(INPUT))
        if sent != 1:
            raise RuntimeError(f"SendInput failed with Win32 error {ctypes.get_last_error()}")
