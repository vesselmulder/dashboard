"""Coleta de diagnóstico do ambiente (build de diagnóstico).

Objetivo: descobrir por que o agente funciona numa máquina e falha em outra
(Windows, DPI/escala, permissões, pastas sem escrita, URL do backend, RVAs).

Regras deste módulo:
- 100% local: NADA é enviado para a internet (a única requisição é o GET /health
  já usado pela descoberta de URL, apenas para reportar se o backend responde).
- NUNCA grava segredos: senha, backend.code, tokens e o store de credenciais
  ficam fora do snapshot e do export (ver sanitize_config_text).
- Nenhuma falha de coleta pode derrubar o agente: tudo passa por _safe().
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import sys
import urllib.request
import zipfile
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .paths import AGENT_DATA_DIR

# Marca da build de diagnóstico: aparece no snapshot/log para confirmar que o
# usuário está rodando o .exe certo.
DIAGNOSTICS_BUILD = "diag-1"

# Flag de processo: ligada quando o runtime-config do backend trocou os RVAs
# nesta execução (ver gui._sync_runtime_rvas_worker / relog_orchestrator).
_runtime_rvas_applied = False


def mark_runtime_rvas_applied() -> None:
    global _runtime_rvas_applied
    _runtime_rvas_applied = True


def runtime_rvas_applied() -> bool:
    return _runtime_rvas_applied


def _safe(label: str, fn: Callable[[], str]) -> str:
    """Executa um coletor; em erro devolve a mensagem padrão em vez de lançar."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 — diagnóstico nunca derruba o agente
        return f"não foi possível coletar {label}: {exc!r}"


# ── Coletores ─────────────────────────────────────────────────────────────────

def _windows_version() -> str:
    parts = [platform.platform()]
    try:
        wv = sys.getwindowsversion()  # type: ignore[attr-defined]
        parts.append(f"build {wv.major}.{wv.minor}.{wv.build}")
    except Exception:
        pass
    try:
        parts.append(f"release {platform.release()}, versão {platform.version()}")
    except Exception:
        pass
    return "; ".join(parts)


def _runtime_info(config_path: str | os.PathLike[str]) -> str:
    frozen = bool(getattr(sys, "frozen", False))
    lines = [
        f"empacotado (.exe): {'sim' if frozen else 'não (rodando pelo fonte)'}",
        f"executável: {sys.executable}",
        f"python: {platform.python_version()}",
        f"config.json em uso: {Path(config_path).resolve()}",
        f"pasta de dados: {AGENT_DATA_DIR}",
    ]
    try:
        from .relog_orchestrator import AGENT_VERSION
        lines.append(f"versão do agente: {AGENT_VERSION}")
    except Exception:
        pass
    return "\n".join(lines)


def _elevation() -> str:
    is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    return "sim (administrador)" if is_admin else "não (usuário comum)"


_DPI_AWARENESS_NAMES = {
    0: "DPI unaware (Windows estica a janela — coordenadas podem sair erradas)",
    1: "system DPI aware",
    2: "per-monitor DPI aware",
}


def _dpi_awareness() -> str:
    shcore = ctypes.WinDLL("shcore")
    value = ctypes.c_int(-1)
    hr = shcore.GetProcessDpiAwareness(None, ctypes.byref(value))
    if hr != 0:
        return f"GetProcessDpiAwareness falhou (HRESULT=0x{hr & 0xFFFFFFFF:08X})"
    name = _DPI_AWARENESS_NAMES.get(value.value, "desconhecido")
    return f"{value.value} = {name}"


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


_MONITORINFOF_PRIMARY = 0x1
_MDT_EFFECTIVE_DPI = 0
_LOGPIXELSX = 88


def _monitor_dpi(hmonitor: int) -> int:
    """DPI efetivo do monitor; fallback para o DPI do dispositivo primário."""
    try:
        shcore = ctypes.WinDLL("shcore")
        dpi_x = ctypes.c_uint()
        dpi_y = ctypes.c_uint()
        if shcore.GetDpiForMonitor(
            wintypes.HMONITOR(hmonitor), _MDT_EFFECTIVE_DPI,
            ctypes.byref(dpi_x), ctypes.byref(dpi_y),
        ) == 0:
            return int(dpi_x.value)
    except Exception:
        pass
    user32 = ctypes.WinDLL("user32")
    gdi32 = ctypes.WinDLL("gdi32")
    hdc = user32.GetDC(None)
    try:
        return int(gdi32.GetDeviceCaps(hdc, _LOGPIXELSX))
    finally:
        user32.ReleaseDC(None, hdc)


def _monitor_info(hmonitor: int) -> tuple[_MONITORINFOEXW | None, int]:
    user32 = ctypes.WinDLL("user32")
    info = _MONITORINFOEXW()
    info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
    ok = user32.GetMonitorInfoW(wintypes.HMONITOR(hmonitor), ctypes.byref(info))
    return (info if ok else None), _monitor_dpi(hmonitor)


def _monitors() -> str:
    user32 = ctypes.WinDLL("user32")
    MonitorEnumProc = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
        ctypes.POINTER(_RECT), wintypes.LPARAM,
    )
    lines: list[str] = []

    @MonitorEnumProc
    def callback(hmon: int, _hdc: int, _rect: Any, _lparam: int) -> bool:
        info, dpi = _monitor_info(int(hmon))
        scale = round(dpi / 96 * 100)
        if info is None:
            lines.append(f"  - monitor 0x{int(hmon):X}: GetMonitorInfoW falhou; DPI={dpi} ({scale}%)")
            return True
        r = info.rcMonitor
        primary = " (primário)" if info.dwFlags & _MONITORINFOF_PRIMARY else ""
        lines.append(
            f"  - {info.szDevice}{primary}: {r.right - r.left}x{r.bottom - r.top} "
            f"em ({r.left},{r.top}); DPI={dpi} (escala {scale}%)"
        )
        return True

    if not user32.EnumDisplayMonitors(None, None, callback, 0):
        raise RuntimeError("EnumDisplayMonitors falhou")
    if not lines:
        raise RuntimeError("nenhum monitor enumerado")
    return f"{len(lines)} monitor(es):\n" + "\n".join(lines)


def active_display_count() -> int:
    """Quantos displays o Windows enxerga agora. -1 se a enumeração falhar."""
    try:
        user32 = ctypes.WinDLL("user32")
        MonitorEnumProc = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
            ctypes.POINTER(_RECT), wintypes.LPARAM,
        )
        count = [0]

        @MonitorEnumProc
        def callback(_hmon: int, _hdc: int, _rect: Any, _lparam: int) -> bool:
            count[0] += 1
            return True

        if not user32.EnumDisplayMonitors(None, None, callback, 0):
            return -1
        return count[0]
    except Exception:  # noqa: BLE001
        return -1


# Índices de GetSystemMetrics usados no snapshot.
_SM_CXSCREEN = 0
_SM_CYSCREEN = 1
_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79
_SM_CMONITORS = 80


def _virtual_screen() -> str:
    user32 = ctypes.WinDLL("user32")
    gm = user32.GetSystemMetrics
    return (
        f"tela primária {gm(_SM_CXSCREEN)}x{gm(_SM_CYSCREEN)}; "
        f"tela virtual {gm(_SM_CXVIRTUALSCREEN)}x{gm(_SM_CYVIRTUALSCREEN)} "
        f"a partir de ({gm(_SM_XVIRTUALSCREEN)},{gm(_SM_YVIRTUALSCREEN)}); "
        f"{gm(_SM_CMONITORS)} monitor(es) segundo o Windows"
    )


def _write_test(folder: Path) -> str:
    probe = folder / f"~diag_teste_{os.getpid()}_{datetime.now():%H%M%S%f}.tmp"
    try:
        probe.write_text("teste de escrita do diagnóstico", encoding="utf-8")
        probe.unlink()
        return f"{folder}: escrita OK"
    except Exception as exc:
        try:
            if probe.exists():
                probe.unlink()
        except Exception:
            pass
        return f"{folder}: FALHOU ({exc})"


def _write_tests(config_path: str | os.PathLike[str]) -> str:
    config_dir = Path(config_path).resolve().parent
    results = [_write_test(config_dir)]
    if Path(AGENT_DATA_DIR).resolve() != config_dir:
        results.append(_write_test(Path(AGENT_DATA_DIR)))
    return "\n".join(f"  - {item}" for item in results)


def _backend_status(config_data: dict[str, Any] | None) -> str:
    from . import discovery

    override = ""
    if config_data:
        override = str((config_data.get("backend") or {}).get("api_url") or "")
    url = discovery.resolve_api_url(override=override, timeout=3.0)
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MEGAMU-Agent/1.0"}
    try:
        req = urllib.request.Request(f"{url.rstrip('/')}/health", headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            health = f"/health respondeu HTTP {resp.status}"
    except Exception as exc:
        health = f"/health NÃO respondeu ({exc})"
    # Mesma regra do discovery: URL embutida "pinada" no config não é override.
    if override.strip().rstrip("/") == url and url not in {
        discovery.PRIMARY_API_URL, discovery.FALLBACK_API_URL,
    }:
        origem = "override do config/env"
    else:
        origem = "descoberta automática"
    return f"URL escolhida: {url} ({origem}); {health}"


def _rva_origin(config_path: str | os.PathLike[str], config_data: dict[str, Any] | None) -> str:
    from .config_manager import DEFAULT_CONFIG

    default_memory = DEFAULT_CONFIG.get("memory", {})
    if runtime_rvas_applied():
        return "recebidos do backend (runtime-config) nesta execução"

    # O que está gravado no arquivo (sem o merge dos defaults embutidos).
    file_memory: dict[str, Any] = {}
    try:
        raw = json.loads(Path(config_path).read_text(encoding="utf-8"))
        file_memory = raw.get("memory") or {}
    except Exception:
        pass

    active_memory = (config_data or {}).get("memory") or file_memory
    results = []
    for key in ("type_info_rvas", "method_rvas"):
        active = active_memory.get(key)
        if not active:
            results.append(f"{key}: padrão embutido (DEFAULT_CONFIG)")
        elif active == default_memory.get(key):
            results.append(f"{key}: iguais ao padrão embutido")
        elif file_memory.get(key) == active:
            results.append(f"{key}: do config.json local (≠ padrão; pode ter vindo do backend antes)")
        else:
            results.append(f"{key}: diferentes do padrão embutido")
    return "; ".join(results) + " — se o backend mandar RVAs novos depois deste snapshot, sai um log próprio"


# ── Snapshot ──────────────────────────────────────────────────────────────────

def build_snapshot_text(
    config_path: str | os.PathLike[str],
    config_data: dict[str, Any] | None = None,
) -> str:
    sections = [
        ("build de diagnóstico", lambda: DIAGNOSTICS_BUILD),
        ("data/hora local", lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("versão do Windows", _windows_version),
        ("execução", lambda: _runtime_info(config_path)),
        ("processo elevado (admin)", _elevation),
        ("DPI awareness do processo", _dpi_awareness),
        ("monitores", _monitors),
        ("métricas de tela", _virtual_screen),
        ("teste de escrita", lambda: _write_tests(config_path)),
        ("backend", lambda: _backend_status(config_data)),
        ("origem dos RVAs", lambda: _rva_origin(config_path, config_data)),
    ]
    lines = []
    for label, fn in sections:
        value = _safe(label, fn)
        sep = "\n" if "\n" in value else " "
        lines.append(f"[{label}]{sep}{value}")
    return "\n".join(lines)


def log_environment_snapshot(
    logger: Any,
    config_path: str | os.PathLike[str],
    config_data: dict[str, Any] | None = None,
) -> None:
    """Grava o snapshot no log existente; nunca lança (nem pode derrubar o boot)."""
    try:
        logger.info(
            "=== Snapshot de ambiente (%s) ===\n%s\n=== Fim do snapshot ===",
            DIAGNOSTICS_BUILD,
            build_snapshot_text(config_path, config_data),
        )
        # Aviso direto: sem display e sem modo headless, o input físico vai falhar.
        try:
            headless = bool(
                ((config_data or {}).get("input") or {}).get("headless", {}).get("enabled")
            )
        except Exception:  # noqa: BLE001
            headless = False
        displays = active_display_count()
        if displays == 0 and not headless:
            logger.warning(
                "Nenhum display ativo detectado e o 'Modo sem monitor' está DESLIGADO: "
                "o input físico (cursor/foreground) vai falhar. Ligue o modo sem monitor "
                "nas Configurações ou conecte um display (ex.: dummy plug HDMI)."
            )
    except Exception as exc:  # noqa: BLE001
        try:
            logger.warning("não foi possível coletar o snapshot de ambiente: %r", exc)
        except Exception:
            pass


# ── Janela do jogo (linhas DEBUG no fluxo de relog) ───────────────────────────

_MONITOR_DEFAULTTONEAREST = 2


def describe_window_placement(hwnd: int) -> str:
    """Posição da janela + monitor em que ela está. Sempre retorna string."""
    try:
        user32 = ctypes.WinDLL("user32")
        win = _RECT()
        client = _RECT()
        user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(win))
        user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(client))
        parts = [
            f"janela em ({win.left},{win.top})-({win.right},{win.bottom})",
            f"client {client.right - client.left}x{client.bottom - client.top}",
        ]
        hmon = user32.MonitorFromWindow(wintypes.HWND(hwnd), _MONITOR_DEFAULTTONEAREST)
        if hmon:
            info, dpi = _monitor_info(int(hmon))
            if info is not None:
                r = info.rcMonitor
                primary = " primário" if info.dwFlags & _MONITORINFOF_PRIMARY else ""
                parts.append(
                    f"monitor {info.szDevice}{primary} {r.right - r.left}x{r.bottom - r.top} "
                    f"em ({r.left},{r.top}) DPI={dpi} (escala {round(dpi / 96 * 100)}%)"
                )
        return "; ".join(parts)
    except Exception as exc:  # noqa: BLE001
        return f"não foi possível coletar posição da janela: {exc!r}"


# ── Export (botão da GUI) ─────────────────────────────────────────────────────

def sanitize_config_text(raw_text: str) -> str:
    """Copia do config.json sem segredos. Em caso de dúvida, remove.

    Se o JSON não parsear, devolve um placeholder — NUNCA o texto bruto,
    que poderia conter a senha.
    """
    try:
        data = json.loads(raw_text)
    except Exception as exc:
        return json.dumps(
            {"erro": f"config.json não pôde ser lido como JSON ({exc}); conteúdo omitido por segurança"},
            ensure_ascii=False, indent=2,
        )

    def scrub(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                lowered = str(key).lower()
                if any(word in lowered for word in ("password", "senha", "token", "secret")):
                    node[key] = "(removido)"
                else:
                    scrub(value)
        elif isinstance(node, list):
            for item in node:
                scrub(item)

    if isinstance(data, dict):
        account = data.get("account")
        if isinstance(account, dict) and "password" in account:
            account["password"] = "(removido)"
        backend = data.get("backend")
        if isinstance(backend, dict) and "code" in backend:
            backend["code"] = "(removido)"
    scrub(data)
    return json.dumps(data, ensure_ascii=False, indent=2)


def _desktop_dir() -> Path:
    """Área de Trabalho real (cobre redirecionamento para OneDrive)."""
    try:
        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_uint32),
                ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        # FOLDERID_Desktop = {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
        folder_id = _GUID(
            0xB4BFCC3A, 0xDB2C, 0x424C,
            (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41),
        )
        path_ptr = ctypes.c_wchar_p()
        shell32 = ctypes.WinDLL("shell32")
        ole32 = ctypes.WinDLL("ole32")
        if shell32.SHGetKnownFolderPath(
            ctypes.byref(folder_id), 0, None, ctypes.byref(path_ptr)
        ) == 0 and path_ptr.value:
            desktop = Path(path_ptr.value)
            ole32.CoTaskMemFree(path_ptr)
            if desktop.is_dir():
                return desktop
    except Exception:
        pass
    fallback = Path.home() / "Desktop"
    if fallback.is_dir():
        return fallback
    return Path(AGENT_DATA_DIR)


def export_diagnostics_zip(
    config_path: str | os.PathLike[str],
    config_data: dict[str, Any] | None = None,
) -> Path:
    """Gera diagnostico_megamu_<data_hora>.zip na Área de Trabalho.

    Conteúdo: 5 logs mais recentes + ambiente.txt (snapshot fresco) +
    config_sanitizado.json (sem senha/code). Exceções sobem para o chamador
    (a GUI mostra messagebox).
    """
    target = _desktop_dir() / f"diagnostico_megamu_{datetime.now():%Y%m%d_%H%M%S}.zip"

    logs_dir = Path(AGENT_DATA_DIR) / "logs"
    log_files: list[Path] = []
    try:
        log_files = sorted(
            logs_dir.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True
        )[:5]
    except OSError:
        pass

    snapshot = build_snapshot_text(config_path, config_data)

    config_file = Path(config_path)
    if config_file.exists():
        sanitized = sanitize_config_text(config_file.read_text(encoding="utf-8"))
    else:
        sanitized = json.dumps(
            {"erro": f"config.json não encontrado em {config_file}"},
            ensure_ascii=False, indent=2,
        )

    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("ambiente.txt", snapshot)
        bundle.writestr("config_sanitizado.json", sanitized)
        for log_path in log_files:
            try:
                bundle.write(log_path, arcname=f"logs/{log_path.name}")
            except OSError:
                # Log em uso por outro processo: copia via leitura tolerante.
                try:
                    bundle.writestr(
                        f"logs/{log_path.name}",
                        log_path.read_text(encoding="utf-8", errors="replace"),
                    )
                except OSError:
                    pass
    return target
