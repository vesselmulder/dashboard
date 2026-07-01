from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any, Callable

from . import diagnostics


# Responsavel por achar, redimensionar e enviar mensagens para a janela real do
# jogo. Ele nao faz leitura de memoria e nao decide estados; apenas opera HWND e
# conversao de coordenadas.

user32 = ctypes.WinDLL("user32", use_last_error=True)

# Constantes WinAPI usadas para restaurar/redimensionar a janela.
SW_RESTORE = 9
SW_SHOW = 5
GWL_STYLE = -16
GWL_EXSTYLE = -20
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
# Posta o reposicionamento na fila da thread da janela em vez de ENVIAR síncrono.
# Sem isso, SetWindowPos BLOQUEIA até a thread do jogo processar a mensagem — e numa
# tela ociosa/2º plano a main thread fica "parada" (não bombeia mensagens), travando o
# agente sem timeout. Com async o agente nunca bloqueia (o resize aplica quando o jogo
# rodar um frame). Usado no modo memória (cliente pode estar parado).
SWP_ASYNCWINDOWPOS = 0x4000

# Mensagens de mouse postadas direto no HWND. Esse caminho tenta interagir com a
# UI sem mover o cursor fisico do usuario.
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEWHEEL = 0x020A
MK_LBUTTON = 0x0001

# Mensagens de teclado postadas direto no HWND (modo sem monitor): não dependem
# de foreground nem do estado real do teclado.
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


@dataclass(frozen=True)
class WindowInfo:
    """Snapshot da janela atual do jogo."""

    hwnd: int
    title: str
    width: int
    height: int


EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetClientRect.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = wintypes.LONG
user32.AdjustWindowRectEx.argtypes = [
    ctypes.POINTER(RECT),
    wintypes.DWORD,
    wintypes.BOOL,
    wintypes.DWORD,
]
user32.AdjustWindowRectEx.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT

# Necessario para forcar foreground de forma robusta (AttachThreadInput).
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.SetActiveWindow.argtypes = [wintypes.HWND]
user32.SetActiveWindow.restype = wintypes.HWND
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsZoomed.restype = wintypes.BOOL


class WindowController:
    def __init__(self, config: Any, logger: Any) -> None:
        self.config = config
        self.logger = logger
        self.window: WindowInfo | None = None

    def wait_for_main_window(self, pid: int) -> WindowInfo:
        """Espera uma janela visivel pertencente ao pid informado."""
        hint = self.config.get("game.window_title_hint")
        timeout = self.config.timeout("window_seconds")
        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:
            window = self.find_main_window(pid, title_hint=hint)
            if window:
                self.window = window
                self.logger.info(
                    "Main window ready: hwnd=0x%X title=%r client=%sx%s",
                    window.hwnd,
                    window.title,
                    window.width,
                    window.height,
                )
                return window
            time.sleep(0.25)

        raise TimeoutError(f"Timed out waiting for main window for pid {pid}")

    def find_main_window(self, pid: int, title_hint: str | None = None) -> WindowInfo | None:
        """Retorna a maior janela visivel do processo, opcionalmente filtrada por titulo."""
        matches: list[WindowInfo] = []

        @EnumWindowsProc
        def callback(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            window_pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(window_pid))
            if int(window_pid.value) != pid:
                return True

            title_len = user32.GetWindowTextLengthW(hwnd)
            if title_len <= 0:
                return True
            title_buffer = ctypes.create_unicode_buffer(title_len + 1)
            user32.GetWindowTextW(hwnd, title_buffer, title_len + 1)
            title = title_buffer.value
            if title_hint and title_hint.lower() not in title.lower():
                return True

            rect = RECT()
            if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
                return True
            width = max(0, rect.right - rect.left)
            height = max(0, rect.bottom - rect.top)
            if width <= 0 or height <= 0:
                return True
            matches.append(WindowInfo(hwnd=int(hwnd), title=title, width=width, height=height))
            return True

        user32.EnumWindows(callback, 0)
        if not matches:
            return None
        best = max(matches, key=lambda item: item.width * item.height)
        self.logger.debug("Janela encontrada: %s", diagnostics.describe_window_placement(best.hwnd))
        return best

    def bring_to_front(self) -> None:
        """Forca a janela do jogo para o foreground antes de teclado/mouse.

        SetForegroundWindow sozinho falha quando o processo chamador nao esta em
        foco (lock do Windows). O truque AttachThreadInput liga a fila de input
        da nossa thread a do foreground/alvo, permitindo a troca. Sem isso, o
        wheel e os cliques injetados nao chegam na janela do jogo.
        """
        window = self.require_window()
        hwnd = window.hwnd
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(hwnd, SW_SHOW)

        # Modo sem monitor: o input vai por mensagens direto ao HWND, que não
        # precisa de foreground. SetForegroundWindow sem display é instável e
        # lento; basta garantir que a janela não está minimizada (acima).
        if bool(self.config.get("input.headless.enabled", False)) and bool(
            self.config.get("input.headless.skip_bring_to_front", True)
        ):
            if not getattr(self, "_headless_front_logged", False):
                self._headless_front_logged = True
                self.logger.info(
                    "Modo sem monitor: pulando foreground (input por mensagens à janela)."
                )
            return

        if user32.GetForegroundWindow() == hwnd:
            time.sleep(0.05)
            return

        current_thread = kernel32.GetCurrentThreadId()
        target_thread = user32.GetWindowThreadProcessId(hwnd, None)
        foreground = user32.GetForegroundWindow()
        fg_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0

        attached: list[int] = []
        for thread_id in {fg_thread, target_thread}:
            if thread_id and thread_id != current_thread:
                if user32.AttachThreadInput(current_thread, thread_id, True):
                    attached.append(thread_id)
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SetActiveWindow(hwnd)
        finally:
            for thread_id in attached:
                user32.AttachThreadInput(current_thread, thread_id, False)

        time.sleep(0.12)
        if user32.GetForegroundWindow() != hwnd:
            self.logger.warning(
                "Nao consegui colocar a janela do jogo em foreground; o input pode nao funcionar. "
                "Evite mexer em outras janelas enquanto o agente roda."
            )

    def require_window(self) -> WindowInfo:
        if not self.window:
            raise RuntimeError("Window is not initialized")
        return self.window

    def refresh_client_size(self) -> tuple[int, int]:
        """Atualiza largura/altura da area cliente, excluindo borda e barra."""
        window = self.require_window()
        if not user32.IsWindow(window.hwnd):
            raise RuntimeError("Game window is no longer available")
        rect = RECT()
        if not user32.GetClientRect(window.hwnd, ctypes.byref(rect)):
            raise RuntimeError("GetClientRect failed")
        width = max(0, rect.right - rect.left)
        height = max(0, rect.bottom - rect.top)
        self.window = WindowInfo(window.hwnd, window.title, width, height)
        return width, height

    def resize_client(
        self, target_width: int, target_height: int, non_blocking: bool = False
    ) -> WindowInfo:
        """Redimensiona a janela para que a area interna fique no tamanho alvo.

        `non_blocking`: usa APIs assíncronas (ShowWindowAsync + SWP_ASYNCWINDOWPOS) para
        NUNCA bloquear o agente. No modo memória o cliente pode estar com a main thread
        "parada" (tela ociosa/2º plano, parada em ntdll): aí o SetWindowPos SÍNCRONO
        trava o agente sem timeout (foi o que fez o agente "parar sozinho"). Em async o
        resize é só postado e aplica quando o jogo rodar um frame."""
        window = self.require_window()
        # Uma janela maximizada (ou minimizada) ignora SetWindowPos: o Windows
        # mantem o estado e descarta o novo tamanho. Restaura antes de redimensionar.
        if user32.IsZoomed(window.hwnd) or user32.IsIconic(window.hwnd):
            self.logger.info("Janela maximizada/minimizada; restaurando antes de redimensionar.")
            if non_blocking:
                user32.ShowWindowAsync(window.hwnd, SW_RESTORE)  # não bloqueia
            else:
                user32.ShowWindow(window.hwnd, SW_RESTORE)
            time.sleep(0.15)
        window_rect = RECT()
        if not user32.GetWindowRect(window.hwnd, ctypes.byref(window_rect)):
            raise RuntimeError("GetWindowRect failed")

        style = user32.GetWindowLongW(window.hwnd, GWL_STYLE)
        ex_style = user32.GetWindowLongW(window.hwnd, GWL_EXSTYLE)
        adjusted = RECT(0, 0, int(target_width), int(target_height))
        if not user32.AdjustWindowRectEx(
            ctypes.byref(adjusted),
            wintypes.DWORD(style),
            False,
            wintypes.DWORD(ex_style),
        ):
            raise RuntimeError("AdjustWindowRectEx failed")

        total_width = int(adjusted.right - adjusted.left)
        total_height = int(adjusted.bottom - adjusted.top)
        flags = SWP_NOZORDER | SWP_NOACTIVATE
        if non_blocking:
            flags |= SWP_ASYNCWINDOWPOS
        self.logger.info(
            "Resizing game window client to %sx%s (outer %sx%s)%s",
            target_width,
            target_height,
            total_width,
            total_height,
            " [async]" if non_blocking else "",
        )
        if not user32.SetWindowPos(
            window.hwnd,
            None,
            int(window_rect.left),
            int(window_rect.top),
            total_width,
            total_height,
            flags,
        ):
            raise RuntimeError("SetWindowPos failed")
        if non_blocking:
            # O resize foi só POSTADO; não dá p/ confirmar o tamanho agora (a thread do
            # jogo aplica depois). Não bloqueia/valida — segue o fluxo.
            self.logger.info("Resize postado (async); aplica quando o jogo rodar um frame.")
            return self.require_window()
        time.sleep(0.2)
        width, height = self.refresh_client_size()
        self.logger.info("Window client after resize: %sx%s", width, height)
        self.logger.debug(
            "Resize diagnóstico: pedido %sx%s, obtido %sx%s; %s",
            target_width, target_height, width, height,
            diagnostics.describe_window_placement(window.hwnd),
        )
        if abs(width - int(target_width)) > 4 or abs(height - int(target_height)) > 4:
            self.logger.warning(
                "Redimensionamento nao atingiu o alvo (%sx%s); ficou %sx%s. A janela pode "
                "estar em fullscreen/borderless ou bloqueada. Verifique a config do jogo.",
                target_width, target_height, width, height,
            )
        return self.require_window()

    def design_to_client(self, x: float, y: float) -> tuple[int, int]:
        """Converte coordenada 1280x720 do config para o tamanho real da janela."""
        width, height = self.refresh_client_size()
        design_width = float(self.config.get("input.design_width", 1280))
        design_height = float(self.config.get("input.design_height", 720))
        return round(x * width / design_width), round(y * height / design_height)

    def client_to_screen(self, x: int, y: int) -> tuple[int, int]:
        """Converte coordenada relativa a janela para coordenada absoluta da tela."""
        window = self.require_window()
        point = POINT(x, y)
        if not user32.ClientToScreen(window.hwnd, ctypes.byref(point)):
            raise RuntimeError("ClientToScreen failed")
        return int(point.x), int(point.y)

    def client_screen_bbox(self) -> tuple[int, int, int, int]:
        """Retorna a area cliente em coordenadas absolutas da tela."""
        width, height = self.refresh_client_size()
        left, top = self.client_to_screen(0, 0)
        return left, top, left + width, top + height

    def post_click_client(self, x: int, y: int) -> None:
        """Simula clique via PostMessage, sem mover o mouse fisico."""
        self.require_window()
        self._post_message(WM_MOUSEMOVE, 0, self._lparam(x, y))
        time.sleep(0.02)
        self._post_message(WM_LBUTTONDOWN, MK_LBUTTON, self._lparam(x, y))
        time.sleep(0.04)
        self._post_message(WM_LBUTTONUP, 0, self._lparam(x, y))

    def post_move_client(self, x: int, y: int) -> None:
        """Atualiza a posicao logica do mouse dentro da janela sem clicar."""
        self._post_message(WM_MOUSEMOVE, 0, self._lparam(x, y))

    def post_mouse_down_client(self, x: int, y: int) -> None:
        """So o botao esquerdo DOWN via mensagem (o caller controla o gap ate o UP,
        para humanizar o tempo de pressao do clique)."""
        self._post_message(WM_LBUTTONDOWN, MK_LBUTTON, self._lparam(x, y))

    def post_mouse_up_client(self, x: int, y: int) -> None:
        """So o botao esquerdo UP via mensagem."""
        self._post_message(WM_LBUTTONUP, 0, self._lparam(x, y))

    def post_key_client(self, vk: int, hold_seconds: float = 0.0) -> None:
        """Tecla virtual via WM_KEYDOWN/WM_KEYUP direto no HWND (modo sem monitor).

        lParam carrega o scancode (MapVirtualKeyW) e os bits de transicao do KEYUP
        para maxima compatibilidade com apps que inspecionam a mensagem.
        """
        self.require_window()
        scan = int(user32.MapVirtualKeyW(int(vk), 0)) & 0xFF
        down_lparam = 1 | (scan << 16)
        up_lparam = 1 | (scan << 16) | (1 << 30) | (1 << 31)
        self._post_message(WM_KEYDOWN, int(vk), down_lparam)
        if hold_seconds and hold_seconds > 0:
            time.sleep(float(hold_seconds))
        self._post_message(WM_KEYUP, int(vk), up_lparam)

    def post_char_client(self, codepoint: int) -> None:
        """Um caractere de texto via WM_CHAR (digitação no modo sem monitor)."""
        self.require_window()
        self._post_message(WM_CHAR, int(codepoint), 1)

    def post_wheel_client(self, x: int, y: int, delta: int) -> None:
        """Envia scroll via PostMessage. WM_MOUSEWHEEL espera lParam em tela."""
        screen_x, screen_y = self.client_to_screen(x, y)
        wparam = ((int(delta) & 0xFFFF) << 16) & 0xFFFFFFFF
        self._post_message(WM_MOUSEMOVE, 0, self._lparam(x, y))
        self._post_message(WM_MOUSEWHEEL, wparam, self._lparam(screen_x, screen_y))

    def post_drag_client(
        self,
        start_x: int,
        start_y: int,
        end_x: int,
        end_y: int,
        duration_seconds: float = 0.45,
        steps: int = 18,
    ) -> None:
        """Arrasta dentro da janela via mensagens, usado na lista de contas."""
        steps = max(2, int(steps))
        delay = max(0.01, float(duration_seconds) / steps)
        self._post_message(WM_MOUSEMOVE, 0, self._lparam(start_x, start_y))
        time.sleep(0.03)
        self._post_message(WM_LBUTTONDOWN, MK_LBUTTON, self._lparam(start_x, start_y))
        for index in range(1, steps + 1):
            t = index / steps
            x = round(start_x + (end_x - start_x) * t)
            y = round(start_y + (end_y - start_y) * t)
            self._post_message(WM_MOUSEMOVE, MK_LBUTTON, self._lparam(x, y))
            time.sleep(delay)
        self._post_message(WM_LBUTTONUP, 0, self._lparam(end_x, end_y))

    def close_window(self) -> None:
        window = self.require_window()
        user32.PostMessageW(window.hwnd, 0x0010, 0, 0)  # WM_CLOSE

    def _post_message(self, message: int, wparam: int, lparam: int) -> None:
        """Wrapper que transforma falha de PostMessageW em excecao legivel."""
        window = self.require_window()
        if not user32.PostMessageW(window.hwnd, message, wparam, lparam):
            raise RuntimeError(
                f"PostMessageW(0x{message:X}) failed with Win32 error {ctypes.get_last_error()}"
            )

    @staticmethod
    def _lparam(x: int, y: int) -> int:
        """Empacota x/y no formato LOWORD/HIWORD exigido pelas mensagens Win32."""
        return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)
