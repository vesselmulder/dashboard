from __future__ import annotations

import ctypes
import logging
import struct
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Iterable

from .offsets import Il2CppOffsets

# Logger filho de "relogbot" -> cai no arquivo de log (ver logger.py). Usado para o
# rastro detalhado do main_thread_call (diagnóstico de crash do jogo no hijack).
logger = logging.getLogger("relogbot.memory")

# CreateToolhelp32Snapshot pode falhar com ERROR_BAD_LENGTH (24) enquanto a lista
# de modulos do processo ainda esta mudando (logo apos o jogo iniciar). A MS
# recomenda repetir a chamada ate ter sucesso.
_ERROR_BAD_LENGTH = 24


# Camada baixa de WinAPI. Este modulo nao conhece o fluxo do jogo; ele apenas
# abre o processo, lista modulos e le/escreve bytes em enderecos informados.
# A regra de seguranca fica aqui: escrita e chamadas remotas so funcionam se a
# config habilitar explicitamente allow_write/allow_remote_calls.

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008
PROCESS_CREATE_THREAD = 0x0002
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000

TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
MAX_PATH = 260
MAX_MODULE_NAME32 = 255
MEM_COMMIT = 0x00001000
MEM_RESERVE = 0x00002000
MEM_RELEASE = 0x00008000
PAGE_EXECUTE_READWRITE = 0x40
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.ReadProcessMemory.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.ReadProcessMemory.restype = wintypes.BOOL
kernel32.WriteProcessMemory.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.WriteProcessMemory.restype = wintypes.BOOL
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.VirtualAllocEx.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    ctypes.c_size_t,
    wintypes.DWORD,
    wintypes.DWORD,
]
kernel32.VirtualAllocEx.restype = ctypes.c_void_p
kernel32.VirtualFreeEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
kernel32.VirtualFreeEx.restype = wintypes.BOOL
kernel32.CreateRemoteThread.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.CreateRemoteThread.restype = wintypes.HANDLE
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.GetExitCodeThread.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
kernel32.GetExitCodeThread.restype = wintypes.BOOL

# ── Thread hijack (executor na main thread do jogo) ───────────────────────────
# Métodos de Unity UI precisam rodar na main thread; CreateRemoteThread cria uma
# thread nova e crasha. Em vez disso suspendemos a main thread, redirecionamos o
# RIP para um stub que chama o método e estaciona, e depois restauramos o CONTEXT
# original inteiro pelo Python (mais seguro que o stub se auto-restaurar).
THREAD_GET_CONTEXT = 0x0008
THREAD_SET_CONTEXT = 0x0010
THREAD_SUSPEND_RESUME = 0x0002
THREAD_QUERY_INFORMATION = 0x0040
THREAD_SET_INFORMATION = 0x0020  # necessário p/ SetThreadPriority (boost no hijack)
# AMD64 | CONTROL | INTEGER | FLOATING_POINT  (suficiente p/ salvar e restaurar).
CONTEXT_AMD64 = 0x00100000
CONTEXT_FULL = CONTEXT_AMD64 | 0x1 | 0x2 | 0x8
_CONTEXT_SIZE = 1232  # sizeof(CONTEXT) no AMD64
# Offsets dos campos que tocamos dentro de CONTEXT (AMD64).
_CTX_FLAGS = 0x30
_CTX_RSP = 0x98
_CTX_RIP = 0xF8

kernel32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenThread.restype = wintypes.HANDLE
kernel32.SuspendThread.argtypes = [wintypes.HANDLE]
kernel32.SuspendThread.restype = wintypes.DWORD
kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
kernel32.ResumeThread.restype = wintypes.DWORD
kernel32.GetThreadContext.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
kernel32.GetThreadContext.restype = wintypes.BOOL
kernel32.SetThreadContext.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
kernel32.SetThreadContext.restype = wintypes.BOOL

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.EnumWindows.argtypes = [_EnumWindowsProc, wintypes.LPARAM]
_user32.EnumWindows.restype = wintypes.BOOL
_user32.IsWindowVisible.argtypes = [wintypes.HWND]
_user32.IsWindowVisible.restype = wintypes.BOOL


def main_thread_id_for_pid(pid: int) -> int:
    """Thread da main do Unity = a dona da janela visível do processo."""
    found: list[int] = []

    @_EnumWindowsProc
    def _cb(hwnd: int, _lparam: int) -> bool:
        if not _user32.IsWindowVisible(hwnd):
            return True
        wpid = wintypes.DWORD()
        tid = _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value == pid and tid:
            found.append(int(tid))
            return False  # para a enumeração
        return True

    _user32.EnumWindows(_cb, 0)
    if not found:
        raise MemoryReadError(f"Nenhuma janela visível encontrada para o pid {pid}")
    return found[0]


class MemoryReadError(RuntimeError):
    pass


class MainThreadStuck(Exception):
    """A main thread do jogo ficou presa num método injetado que NÃO retornou (timeout do
    stub). O cliente é IRRECUPERÁVEL: tentar um novo main_thread_call re-sequestra a mesma
    thread travada no meio de outro método e CRASHA o jogo ("parou de funcionar"). Esta
    exceção NÃO herda de MemoryReadError de propósito — assim ela passa pelos vários
    `except MemoryReadError` que re-tentam/continuam e sobe até o run(), que falha o relog
    para o orquestrador MATAR e reabrir o cliente limpo."""


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    exe_name: str


@dataclass(frozen=True)
class ModuleInfo:
    name: str
    path: str
    base_address: int
    size: int


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * MAX_PATH),
    ]


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD),
        ("modBaseAddr", ctypes.c_void_p),
        ("modBaseSize", wintypes.DWORD),
        ("hModule", wintypes.HMODULE),
        ("szModule", wintypes.WCHAR * (MAX_MODULE_NAME32 + 1)),
        ("szExePath", wintypes.WCHAR * MAX_PATH),
    ]


kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32FirstW.restype = wintypes.BOOL
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.restype = wintypes.BOOL
kernel32.Module32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
kernel32.Module32FirstW.restype = wintypes.BOOL
kernel32.Module32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
kernel32.Module32NextW.restype = wintypes.BOOL


def _raise_last_error(prefix: str) -> None:
    code = ctypes.get_last_error()
    raise MemoryReadError(f"{prefix} failed with Win32 error {code}")


def iter_processes() -> Iterable[ProcessInfo]:
    """Enumera processos pelo snapshot do Windows ToolHelp."""
    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snapshot == INVALID_HANDLE_VALUE:
        _raise_last_error("CreateToolhelp32Snapshot(process)")

    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            yield ProcessInfo(pid=int(entry.th32ProcessID), exe_name=entry.szExeFile)
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)


def iter_modules(pid: int) -> Iterable[ModuleInfo]:
    """Enumera modulos carregados por um processo, incluindo DLLs 32/64 bits."""
    flags = TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32
    snapshot = INVALID_HANDLE_VALUE
    for attempt in range(20):
        snapshot = kernel32.CreateToolhelp32Snapshot(flags, wintypes.DWORD(pid))
        if snapshot != INVALID_HANDLE_VALUE:
            break
        code = ctypes.get_last_error()
        if code != _ERROR_BAD_LENGTH:
            raise MemoryReadError(f"CreateToolhelp32Snapshot(module) failed with Win32 error {code}")
        time.sleep(0.1)  # modulos ainda carregando; repete conforme a MS recomenda
    if snapshot == INVALID_HANDLE_VALUE:
        _raise_last_error("CreateToolhelp32Snapshot(module)")

    try:
        entry = MODULEENTRY32W()
        entry.dwSize = ctypes.sizeof(MODULEENTRY32W)
        ok = kernel32.Module32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            yield ModuleInfo(
                name=entry.szModule,
                path=entry.szExePath,
                base_address=int(entry.modBaseAddr or 0),
                size=int(entry.modBaseSize),
            )
            ok = kernel32.Module32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)


class MemoryReader:
    def __init__(self, pid: int, allow_write: bool = False, allow_remote_calls: bool = False) -> None:
        self.pid = pid
        self.allow_write = allow_write
        self.allow_remote_calls = allow_remote_calls
        # Acesso minimo: leitura + consulta. Escrita e CreateRemoteThread sao
        # adicionados somente quando a config permite, para evitar usar
        # privilegios perigosos por acidente.
        access = (
            PROCESS_VM_READ
            | PROCESS_QUERY_INFORMATION
            | PROCESS_QUERY_LIMITED_INFORMATION
            | SYNCHRONIZE
        )
        if allow_write or allow_remote_calls:
            access |= PROCESS_VM_WRITE | PROCESS_VM_OPERATION
        if allow_remote_calls:
            access |= PROCESS_CREATE_THREAD
        self.handle = kernel32.OpenProcess(access, False, wintypes.DWORD(pid))
        if not self.handle:
            _raise_last_error(f"OpenProcess({pid})")
        self._module_ranges: dict[str, tuple[int, int]] = {}
        # Vira True quando um main_thread_call não retornou (thread presa). A partir daí
        # NENHUM hijack novo é tentado (re-sequestrar a thread travada crasha o jogo).
        self._stuck = False
        # Sinais de contenção para o orquestrador recuar sob carga (Parte A): tempo do
        # último/maior "catch" da main thread no hijack. Em máquina ociosa fica <1s;
        # sob GPU saturada (muitos clientes) sobe para vários segundos antes de crashar.
        self.last_capture_seconds = 0.0
        self.max_capture_seconds = 0.0

    def _module_range(self, module_name: str) -> tuple[int, int]:
        """(base, fim) de um módulo do processo, cacheado por nome."""
        key = module_name.lower()
        cached = self._module_ranges.get(key)
        if cached is None:
            lo = hi = 0
            for module in iter_modules(self.pid):
                if module.name.lower() == key:
                    lo, hi = module.base_address, module.base_address + module.size
                    break
            cached = (lo, hi)
            self._module_ranges[key] = cached
        return cached

    def _module_of(self, addr: int) -> str:
        """Nome do módulo que contém `addr` (diagnóstico). '?' se nenhum casar."""
        table = getattr(self, "_module_table", None)
        if table is None:
            table = []
            try:
                for m in iter_modules(self.pid):
                    if m.base_address:
                        table.append((m.base_address, m.base_address + m.size, m.name))
            except Exception:  # noqa: BLE001 — diagnóstico best-effort
                pass
            table.sort()
            self._module_table = table
        for lo, hi, name in table:
            if lo <= addr < hi:
                return name
        return "?"

    def process_exited(self) -> bool:
        """True se o processo do jogo já saiu/morreu. self.handle tem SYNCHRONIZE, então
        WaitForSingleObject(handle, 0) retorna WAIT_OBJECT_0 (0) quando ele encerrou.
        Usado p/ diagnosticar crash do jogo durante o hijack (main_thread_call)."""
        if not self.handle:
            return True
        try:
            return kernel32.WaitForSingleObject(self.handle, 0) == 0  # WAIT_OBJECT_0
        except Exception:  # noqa: BLE001 — diagnóstico best-effort
            return False

    def close(self) -> None:
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self) -> "MemoryReader":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def module(self, module_name: str) -> ModuleInfo:
        """Busca o modulo pelo nome, usado para obter base(GameAssembly.dll)."""
        for module in iter_modules(self.pid):
            if module.name.lower() == module_name.lower():
                return module
        raise MemoryReadError(f"Module {module_name!r} not found in pid {self.pid}")

    def read(self, address: int, size: int) -> bytes:
        """Le exatamente size bytes. Falha se o endereco for nulo/invalido."""
        if not address:
            raise MemoryReadError("Attempted to read null address")
        buffer = (ctypes.c_ubyte * size)()
        bytes_read = ctypes.c_size_t()
        ok = kernel32.ReadProcessMemory(
            self.handle,
            ctypes.c_void_p(address),
            buffer,
            size,
            ctypes.byref(bytes_read),
        )
        if not ok or bytes_read.value != size:
            _raise_last_error(f"ReadProcessMemory(0x{address:X}, {size})")
        return bytes(buffer)

    def read_ptr(self, address: int) -> int:
        return struct.unpack("<Q", self.read(address, 8))[0]

    def read_int32(self, address: int) -> int:
        return struct.unpack("<i", self.read(address, 4))[0]

    def read_uint32(self, address: int) -> int:
        return struct.unpack("<I", self.read(address, 4))[0]

    def read_float(self, address: int) -> float:
        return struct.unpack("<f", self.read(address, 4))[0]

    def read_bool(self, address: int) -> bool:
        return self.read(address, 1) != b"\x00"

    def read_il2cpp_string(self, address: int, max_chars: int = 512) -> str | None:
        """Le System.String IL2CPP: length em +0x10 e UTF-16 em +0x14."""
        if not address:
            return None
        length = self.read_int32(address + Il2CppOffsets.STRING_LENGTH)
        if length < 0 or length > max_chars:
            raise MemoryReadError(f"Invalid System.String length {length} at 0x{address:X}")
        raw = self.read(address + Il2CppOffsets.STRING_FIRST_CHAR, length * 2)
        return raw.decode("utf-16-le", errors="replace")

    def read_list_elements(self, list_address: int, limit: int = 256) -> list[int]:
        """Le List<T> IL2CPP e devolve ponteiros dos elementos."""
        if not list_address:
            return []
        items = self.read_ptr(list_address + Il2CppOffsets.LIST_ITEMS)
        size = self.read_int32(list_address + Il2CppOffsets.LIST_SIZE)
        if size < 0 or size > limit:
            raise MemoryReadError(f"Invalid List<T> size {size} at 0x{list_address:X}")
        if not items:
            return []
        max_length = self.read_int32(items + Il2CppOffsets.ARRAY_MAX_LENGTH)
        count = min(size, max(0, max_length), limit)
        result: list[int] = []
        for index in range(count):
            result.append(self.read_ptr(items + Il2CppOffsets.ARRAY_FIRST_ELEMENT + index * 8))
        return result

    def write_bool(self, address: int, value: bool) -> None:
        """Escreve apenas um bool; usado para flags simples quando permitido."""
        if not self.allow_write:
            raise MemoryReadError("Memory writes are disabled by config.memory.allow_write")
        data = (ctypes.c_ubyte * 1)(1 if value else 0)
        written = ctypes.c_size_t()
        ok = kernel32.WriteProcessMemory(
            self.handle,
            ctypes.c_void_p(address),
            data,
            1,
            ctypes.byref(written),
        )
        if not ok or written.value != 1:
            _raise_last_error(f"WriteProcessMemory(0x{address:X}, bool)")

    def write_bytes(self, address: int, data: bytes) -> None:
        """Escreve bytes crus. Usado para escrever campos (int/ptr) -- ex.: FollowBody/
        IsFollowing do follow simulado. Protegido por allow_write."""
        if not self.allow_write:
            raise MemoryReadError("Memory writes are disabled by config.memory.allow_write")
        if not address:
            raise MemoryReadError("Attempted to write to null address")
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        written = ctypes.c_size_t()
        ok = kernel32.WriteProcessMemory(
            self.handle, ctypes.c_void_p(address), buf, len(data), ctypes.byref(written)
        )
        if not ok or written.value != len(data):
            _raise_last_error(f"WriteProcessMemory(0x{address:X}, {len(data)} bytes)")

    def write_int32(self, address: int, value: int) -> None:
        self.write_bytes(address, struct.pack("<i", int(value)))

    def write_ptr(self, address: int, value: int) -> None:
        self.write_bytes(address, struct.pack("<Q", int(value) & 0xFFFFFFFFFFFFFFFF))

    def alloc_remote(self, data: bytes = b"", size: int | None = None) -> int:
        """Aloca um buffer no processo remoto (VirtualAllocEx, RWX) e escreve `data`. Usado
        p/ strings C (il2cpp_class_from_name) e o byte[] CRU do pacote de party. Protegido
        por allow_write. O buffer VAZA de propósito (curto, sem dono no jogo)."""
        if not self.allow_write:
            raise MemoryReadError("Memory writes are disabled by config.memory.allow_write")
        n = int(size) if size is not None else len(data)
        if n <= 0:
            raise MemoryReadError("alloc_remote: tamanho inválido")
        addr = kernel32.VirtualAllocEx(self.handle, None, n, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE)
        if not addr:
            _raise_last_error("VirtualAllocEx(alloc_remote)")
        if data:
            self.write_bytes(int(addr), data)
        return int(addr)

    def remote_call_void_this_method(
        self,
        function_address: int,
        this_address: int,
        timeout_ms: int = 5000,
    ) -> int:
        """Executa metodo IL2CPP this-call em thread remota.

        Este caminho fica desligado por padrao porque Unity UI geralmente espera
        rodar na main thread. No teste do botao AccountListAnotherButton isso
        causou crash, entao o fluxo principal prefere input de janela/mouse.
        """
        if not self.allow_remote_calls:
            raise MemoryReadError("Remote calls are disabled by config.memory.allow_remote_calls")
        if not function_address or not this_address:
            raise MemoryReadError("Remote call requires non-null function and this pointer")

        # x64 Windows ABI:
        #   RCX = __this
        #   RDX = MethodInfo* (null is fine for this Unity UI method)
        # The stub reserves shadow space, calls the target method, then returns.
        shellcode = (
            b"\x48\x83\xEC\x28"
            + b"\x48\xB9"
            + struct.pack("<Q", this_address)
            + b"\x31\xD2"
            + b"\x48\xB8"
            + struct.pack("<Q", function_address)
            + b"\xFF\xD0"
            + b"\x48\x83\xC4\x28"
            + b"\xC3"
        )
        remote_code = kernel32.VirtualAllocEx(
            self.handle,
            None,
            len(shellcode),
            MEM_COMMIT | MEM_RESERVE,
            PAGE_EXECUTE_READWRITE,
        )
        if not remote_code:
            _raise_last_error("VirtualAllocEx(remote call stub)")

        thread = None
        try:
            stub_buffer = ctypes.create_string_buffer(shellcode)
            written = ctypes.c_size_t()
            ok = kernel32.WriteProcessMemory(
                self.handle,
                ctypes.c_void_p(remote_code),
                stub_buffer,
                len(shellcode),
                ctypes.byref(written),
            )
            if not ok or written.value != len(shellcode):
                _raise_last_error("WriteProcessMemory(remote call stub)")

            thread_id = wintypes.DWORD()
            thread = kernel32.CreateRemoteThread(
                self.handle,
                None,
                0,
                ctypes.c_void_p(remote_code),
                None,
                0,
                ctypes.byref(thread_id),
            )
            if not thread:
                _raise_last_error("CreateRemoteThread(remote call stub)")

            wait_result = kernel32.WaitForSingleObject(thread, timeout_ms)
            if wait_result == WAIT_TIMEOUT:
                raise MemoryReadError("Remote call timed out")
            if wait_result != WAIT_OBJECT_0:
                raise MemoryReadError(f"Remote call wait failed with result 0x{wait_result:X}")

            exit_code = wintypes.DWORD()
            if not kernel32.GetExitCodeThread(thread, ctypes.byref(exit_code)):
                _raise_last_error("GetExitCodeThread(remote call stub)")
            return int(exit_code.value)
        finally:
            if thread:
                kernel32.CloseHandle(thread)
            kernel32.VirtualFreeEx(self.handle, ctypes.c_void_p(remote_code), 0, MEM_RELEASE)

    def off_thread_call(self, function_address: int, rcx: int = 0, rdx: int = 0,
                        r8: int = 0, r9: int = 0, timeout_ms: int = 8000, label: str = "") -> int:
        """Chama uma função NUMA THREAD REMOTA (CreateRemoteThread), SEM hijackar a main
        thread (logo, sem o risco de crash do hijack sob carga). SÓ é seguro para funções
        OFF-THREAD-SAFE — que NÃO tocam Unity/GC na main thread: o send de rede
        (GSConnection.BFPIIGGMIGN), o party-leave, e lookups de METADADO il2cpp
        (il2cpp_get_corlib/class_from_name/array_class_get). NÃO use para métodos Unity/IL2CPP
        que alocam ou mexem na cena (use main_thread_call). Retorna o RAX completo (64-bit),
        lido de um buffer remoto (o exit code do thread só traz 32-bit).

        ABI x64: rcx/rdx/r8/r9 (4 args inteiros) + shadow 0x20. Na thread nova o RSP entra
        ≡8 (mod16); `sub rsp,0x28` deixa ≡0 antes do `call` (alinhado p/ a ABI)."""
        if not self.allow_remote_calls:
            raise MemoryReadError("Remote calls are disabled by config.memory.allow_remote_calls")
        if not function_address:
            raise MemoryReadError("off_thread_call requires a non-null function")
        # Guarda anti-RVA-stale (como no main_thread_call): a função DEVE cair dentro do
        # GameAssembly.dll (inclui os exports il2cpp_*). RVA defasado aponta p/ fora e
        # EXECUTAR isso crasharia o cliente; falhar aqui é recuperável.
        _ga_lo, _ga_hi = self._module_range("GameAssembly.dll")
        if _ga_hi and not (_ga_lo <= function_address < _ga_hi):
            raise MemoryReadError(
                f"off_thread_call[{label}]: function_address 0x{function_address:X} fora do "
                "GameAssembly.dll (RVA stale?) — recusando p/ não crashar o cliente"
            )
        data = kernel32.VirtualAllocEx(self.handle, None, 0x10, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE)
        code = kernel32.VirtualAllocEx(self.handle, None, 0x100, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE)
        if not data or not code:
            for p in (data, code):
                if p:
                    kernel32.VirtualFreeEx(self.handle, ctypes.c_void_p(p), 0, MEM_RELEASE)
            _raise_last_error("VirtualAllocEx(off_thread_call)")
        result_addr = data  # 8 bytes: RAX do método
        shellcode = (
            b"\x48\xB9" + struct.pack("<Q", rcx)                 # mov rcx, arg0
            + b"\x48\xBA" + struct.pack("<Q", rdx)              # mov rdx, arg1
            + b"\x49\xB8" + struct.pack("<Q", r8)              # mov r8, arg2
            + b"\x49\xB9" + struct.pack("<Q", r9)              # mov r9, arg3
            + b"\x48\x83\xEC\x28"                                # sub rsp, 0x28 (shadow + align)
            + b"\x48\xB8" + struct.pack("<Q", function_address)  # mov rax, fn
            + b"\xFF\xD0"                                        # call rax
            + b"\x48\x83\xC4\x28"                                # add rsp, 0x28
            + b"\x49\xBA" + struct.pack("<Q", result_addr)      # mov r10, result_addr
            + b"\x49\x89\x02"                                    # mov [r10], rax
            + b"\xC3"                                            # ret (a thread encerra)
        )
        thread = None
        try:
            buf = ctypes.create_string_buffer(shellcode)
            written = ctypes.c_size_t()
            if not kernel32.WriteProcessMemory(
                self.handle, ctypes.c_void_p(code), buf, len(shellcode), ctypes.byref(written)
            ) or written.value != len(shellcode):
                _raise_last_error("WriteProcessMemory(off_thread_call stub)")
            tid = wintypes.DWORD()
            thread = kernel32.CreateRemoteThread(
                self.handle, None, 0, ctypes.c_void_p(code), None, 0, ctypes.byref(tid)
            )
            if not thread:
                _raise_last_error("CreateRemoteThread(off_thread_call)")
            wait = kernel32.WaitForSingleObject(thread, timeout_ms)
            if wait == WAIT_TIMEOUT:
                raise MemoryReadError(f"off_thread_call[{label}] estourou {timeout_ms}ms (thread remota presa)")
            if wait != WAIT_OBJECT_0:
                raise MemoryReadError(f"off_thread_call[{label}] wait falhou (0x{wait:X})")
            rax = self.read_ptr(result_addr)
            logger.debug("otcall[%s] fn=0x%X rcx=0x%X rdx=0x%X r8=0x%X r9=0x%X -> 0x%X",
                         label, function_address, rcx, rdx, r8, r9, rax)
            return rax
        finally:
            if thread:
                kernel32.CloseHandle(thread)
            for p in (data, code):
                kernel32.VirtualFreeEx(self.handle, ctypes.c_void_p(p), 0, MEM_RELEASE)

    def main_thread_call(
        self,
        function_address: int,
        rcx: int,
        rdx: int = 0,
        r8: int = 0,
        r9: int = 0,
        xmm2_float: float | None = None,
        stack_args: tuple[int, ...] = (),
        thread_id: int | None = None,
        timeout_ms: int = 20000,
        catch_timeout_s: float = 15.0,
        allow_null_rcx: bool = False,
        boost_priority: bool = True,
        label: str = "",
    ) -> int:
        """Chama um método IL2CPP this-call NA MAIN THREAD do jogo e retorna o RAX.

        Suspende a main thread, redireciona o RIP para um stub (numa stack própria)
        que chama function(rcx, rdx), grava o retorno e estaciona; o Python então
        restaura o CONTEXT original inteiro. Evita o crash do CreateRemoteThread
        (Unity UI exige main thread). rcx = __this; rdx = arg (0 = sem arg).

        `allow_null_rcx`: por padrão rcx=0 é rejeitado (chamada de instância com
        `this` nulo = crash). Métodos ESTÁTICOS recebem o 1º argumento em rcx, então
        um valor legítimo 0 (ex.: QualitySettings.set_vSyncCount(0)) precisa disto.
        """
        if not self.allow_remote_calls:
            raise MemoryReadError("Remote calls are disabled by config.memory.allow_remote_calls")
        if not function_address or (not rcx and not allow_null_rcx):
            raise MemoryReadError("main_thread_call requires non-null function and this/rcx")
        # Guarda anti-RVA-stale (Parte D): a function_address de um metodo IL2CPP DEVE
        # cair dentro do GameAssembly.dll. Um RVA desatualizado/corrompido (jogo
        # atualizou e os RVAs do backend ainda nao chegaram) aponta para FORA do modulo
        # e EXECUTAR isso CRASHA o cliente. Falhar aqui e recuperavel (vira "error" ->
        # o orquestrador reabre o cliente) em vez de derrubar o processo.
        _ga_lo, _ga_hi = self._module_range("GameAssembly.dll")
        if _ga_hi and not (_ga_lo <= function_address < _ga_hi):
            raise MemoryReadError(
                f"main_thread_call[{label}]: function_address 0x{function_address:X} fora do "
                f"GameAssembly.dll (0x{_ga_lo:X}-0x{_ga_hi:X}) — RVA desatualizado/corrompido? "
                "Atualize os RVAs pelo backend."
            )
        # Diagnóstico de crash: se o jogo já morreu ANTES desta chamada, foi a chamada
        # ANTERIOR (ou o jogo sozinho) que crashou — registra e aborta cedo, sem culpar
        # esta. (label identifica a operação: ex. "Button.Press server", "chat onClick".)
        _t_start = time.monotonic()
        if self._stuck:
            # Uma chamada anterior não retornou -> a main thread está presa. Re-sequestrar
            # essa thread (no meio de outro método) é justamente o que CRASHA o jogo.
            # Recusamos qualquer novo hijack e falhamos o relog (cliente será reiniciado).
            raise MainThreadStuck(
                f"main_thread_call[{label}]: main thread presa por uma chamada anterior; "
                "abortando sem hijack (cliente será reiniciado)"
            )
        if self.process_exited():
            raise MemoryReadError(
                f"main_thread_call[{label}]: processo do jogo JÁ ESTAVA MORTO antes da chamada "
                "(crash veio de uma operação anterior ou do próprio jogo)"
            )
        logger.debug("mtcall[%s] START fn=0x%X rcx=0x%X rdx=0x%X r8=0x%X",
                     label, function_address, rcx, rdx, r8)
        if thread_id is None:
            try:
                thread_id = main_thread_id_for_pid(self.pid)
            except Exception as exc:  # noqa: BLE001
                logger.warning("mtcall[%s] não achou a main thread (jogo morrendo? morto=%s): %s",
                               label, self.process_exited(), exc)
                raise

        # Páginas remotas: dados (result 8B + flag 1B), stack do stub e código.
        data = kernel32.VirtualAllocEx(
            self.handle, None, 0x40, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE
        )
        stack = kernel32.VirtualAllocEx(
            self.handle, None, 0x10000, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE
        )
        code = kernel32.VirtualAllocEx(
            self.handle, None, 0x200, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE
        )
        if not data or not stack or not code:
            for page in (data, stack, code):
                if page:
                    kernel32.VirtualFreeEx(self.handle, ctypes.c_void_p(page), 0, MEM_RELEASE)
            _raise_last_error("VirtualAllocEx(main_thread_call)")

        result_addr = data           # 8 bytes: valor de retorno (RAX)
        flag_addr = data + 0x10      # 1 byte: 1 quando o stub terminou
        # Stack 16-alinhada perto do topo da página.
        rsp = (stack + 0x10000 - 0x100) & ~0xF

        # Stub: chama function(rcx, rdx, r8, r9), grava RAX em result, seta flag e
        # estaciona. Caminho PADRÃO: rcx/rdx/r8/R9 (4 regs inteiros) + shadow 0x20 —
        # cobre o auto-move LocalCharacterBody.FBEGPANMKBC(Coord, int type, bool helper).
        # R9 é setado SEMPRE (mesmo =0): métodos de ≤3 args ignoram; mas se ficasse com
        # o valor da thread sequestrada, um arg bool=0 viraria lixo. O caminho ESTENDIDO
        # (abaixo) só é usado quando há float (XMM2) ou args na stack. Os XMM são
        # capturados/restaurados pelo CONTEXT_FULL (inclui FLOATING_POINT), então
        # clobberar XMM2 lá é seguro (volta no restore).
        if xmm2_float is None and not stack_args:
            shellcode = (
                b"\x48\xB9" + struct.pack("<Q", rcx)              # mov rcx, this
                + b"\x48\xBA" + struct.pack("<Q", rdx)            # mov rdx, arg
                + b"\x49\xB8" + struct.pack("<Q", r8)            # mov r8, arg2
                + b"\x49\xB9" + struct.pack("<Q", r9)            # mov r9, arg3
                + b"\x48\x83\xEC\x20"                             # sub rsp, 0x20 (shadow)
                + b"\x48\xB8" + struct.pack("<Q", function_address)  # mov rax, func
                + b"\xFF\xD0"                                     # call rax
                + b"\x48\x83\xC4\x20"                             # add rsp, 0x20
                + b"\x49\xBA" + struct.pack("<Q", result_addr)   # mov r10, result_addr
                + b"\x49\x89\x02"                                 # mov [r10], rax
                + b"\x49\xBA" + struct.pack("<Q", flag_addr)     # mov r10, flag_addr
                + b"\x41\xC6\x02\x01"                             # mov byte [r10], 1
                + b"\xEB\xFE"                                     # jmp $ (estaciona)
            )
        else:
            # reserve = shadow (0x20) + args na stack arredondado p/ 16 (mantém RSP
            # 16-alinhado). Args na stack vão em [rsp+0x20], [rsp+0x28], ...
            n = len(stack_args)
            reserve = 0x20 + ((n * 8 + 15) & ~0xF)
            sc = (
                b"\x48\xB9" + struct.pack("<Q", rcx)             # mov rcx, this
                + b"\x48\xBA" + struct.pack("<Q", rdx)           # mov rdx, arg1 (Coord*)
                + b"\x49\xB8" + struct.pack("<Q", r8)            # mov r8, arg2
                + b"\x49\xB9" + struct.pack("<Q", r9)            # mov r9, arg3 (UnityAction/null)
            )
            if xmm2_float is not None:
                bits = struct.unpack("<I", struct.pack("<f", float(xmm2_float)))[0]
                sc += b"\xB8" + struct.pack("<I", bits)         # mov eax, <float bits>
                sc += b"\x66\x0F\x6E\xD0"                        # movd xmm2, eax
            sc += b"\x48\x81\xEC" + struct.pack("<I", reserve)   # sub rsp, reserve
            for i, val in enumerate(stack_args):
                disp = 0x20 + i * 8                              # mov dword [rsp+disp], imm32
                sc += b"\xC7\x44\x24" + bytes([disp]) + struct.pack("<i", int(val))
            sc += b"\x48\xB8" + struct.pack("<Q", function_address)  # mov rax, func
            sc += b"\xFF\xD0"                                    # call rax
            sc += b"\x48\x81\xC4" + struct.pack("<I", reserve)   # add rsp, reserve
            sc += b"\x49\xBA" + struct.pack("<Q", result_addr)   # mov r10, result_addr
            sc += b"\x49\x89\x02"                                # mov [r10], rax
            sc += b"\x49\xBA" + struct.pack("<Q", flag_addr)     # mov r10, flag_addr
            sc += b"\x41\xC6\x02\x01"                            # mov byte [r10], 1
            sc += b"\xEB\xFE"                                    # jmp $ (estaciona)
            shellcode = sc

        thandle = kernel32.OpenThread(
            THREAD_GET_CONTEXT | THREAD_SET_CONTEXT | THREAD_SUSPEND_RESUME
            | THREAD_QUERY_INFORMATION | THREAD_SET_INFORMATION,
            False,
            wintypes.DWORD(thread_id),
        )
        if not thandle:
            for page in (data, stack, code):
                kernel32.VirtualFreeEx(self.handle, ctypes.c_void_p(page), 0, MEM_RELEASE)
            _raise_last_error(f"OpenThread({thread_id})")

        # Sob contenção de CPU (vários clientes MEGAMU rodando), a main thread do jogo
        # é pouco escalonada e raramente passa por GameAssembly -> o catch abaixo
        # estoura o timeout (era a causa de "tela ociosa" ao selecionar servidor com a
        # máquina cheia). Subimos a prioridade da thread durante o hijack para ela ser
        # escalonada na hora (chega ao GameAssembly rápido e o stub também roda rápido);
        # restauramos no finally. Best-effort (não falha se a API recusar).
        _THREAD_PRIORITY_HIGHEST = 2
        _THREAD_PRIORITY_ERROR_RETURN = 0x7FFFFFFF
        orig_priority = kernel32.GetThreadPriority(thandle) if boost_priority else _THREAD_PRIORITY_ERROR_RETURN
        boosted = (
            boost_priority
            and orig_priority != _THREAD_PRIORITY_ERROR_RETURN
            and bool(kernel32.SetThreadPriority(thandle, _THREAD_PRIORITY_HIGHEST))
        )

        # Buffers de CONTEXT alinhados a 16 (original p/ restaurar, modificado p/ aplicar).
        raw_orig = (ctypes.c_ubyte * (_CONTEXT_SIZE + 16))()
        raw_mod = (ctypes.c_ubyte * (_CONTEXT_SIZE + 16))()
        ctx_orig = (ctypes.addressof(raw_orig) + 15) & ~0xF
        ctx_mod = (ctypes.addressof(raw_mod) + 15) & ~0xF

        suspended = False
        leak_pages = False  # em timeout NÃO restauramos nem liberamos (evita crash)
        try:
            stub = ctypes.create_string_buffer(shellcode)
            written = ctypes.c_size_t()
            if not kernel32.WriteProcessMemory(
                self.handle, ctypes.c_void_p(code), stub, len(shellcode), ctypes.byref(written)
            ) or written.value != len(shellcode):
                _raise_last_error("WriteProcessMemory(main_thread_call stub)")

            # Hijack só é confiável com a thread suspensa em CÓDIGO DE USUÁRIO. Numa
            # tela ociosa a main thread fica quase sempre dentro de um syscall (espera
            # de rede/vsync, RIP em ntdll) e o SetThreadContext não redireciona. Então
            # suspendemos em loop e só seguimos quando pegamos o RIP fora de ntdll —
            # a 60fps a thread volta ao user code a cada frame (~16ms).
            # Só é seguro chamar métodos IL2CPP quando a main thread está executando
            # CÓDIGO DO JOGO (GameAssembly.dll) — i.e., dentro do player loop/managed
            # Update. Numa tela ociosa ela fica a maior parte do tempo num wait do
            # UnityPlayer (vsync/message pump) ou em syscall (ntdll), de onde redirecionar
            # não roda o stub. A cada frame (~16ms) ela passa por GameAssembly; então
            # suspendemos em loop e só seguimos quando o RIP cai dentro de GameAssembly.
            # IMPORTANTE: a folga entre tentativas precisa ser ~1 frame. Com folga curta
            # demais (1ms) suspendemos a thread agressivamente e ela NUNCA avança até
            # GameAssembly (mata de fome) — medido in-world ocioso: ~12% das amostras
            # caem em GameAssembly com folga de ~20ms. ~15ms deixa a thread rodar entre
            # as checagens e a captura ocorre em poucas centenas de ms.
            ga_lo, ga_hi = self._module_range("GameAssembly.dll")
            caught = False
            rip_hist: dict[str, int] = {}  # diagnóstico: onde a thread fica quando NÃO é GA
            samples = 0
            deadline_catch = time.monotonic() + catch_timeout_s
            _capture_start = time.monotonic()
            access_denied_retries = 0
            while time.monotonic() < deadline_catch:
                if kernel32.SuspendThread(thandle) == 0xFFFFFFFF:
                    # Captura o erro AGORA: process_exited() faz chamadas ctypes que
                    # sobrescreveriam o get_last_error do SuspendThread.
                    err = ctypes.get_last_error()
                    if self.process_exited():
                        raise MemoryReadError(
                            f"main_thread_call[{label}]: jogo MORREU durante a captura "
                            "(SuspendThread falhou; processo encerrado) — crash sob carga"
                        )
                    # ACCESS_DENIED (5) ao suspender a main thread em laço agressivo é
                    # frequentemente TRANSITÓRIO (thread em transição de kernel/contenção,
                    # mesmo rodando como admin). Antes qualquer falha aqui era fatal ->
                    # abortava o relog e reiniciava o cliente (~11 ocorrências no log
                    # 20260626). Re-tenta dentro da janela de captura; só falha se for
                    # outro erro ou se persistir até a janela vencer (cai no aviso de
                    # "main thread não passou por GameAssembly").
                    if err == 5:
                        access_denied_retries += 1
                        logger.debug(
                            "mtcall[%s] SuspendThread ACCESS_DENIED (tentativa %d) — re-tentando.",
                            label, access_denied_retries,
                        )
                        time.sleep(0.02)
                        continue
                    raise MemoryReadError(f"SuspendThread(main) failed with Win32 error {err}")
                suspended = True
                ctypes.memset(ctx_orig, 0, _CONTEXT_SIZE)
                struct.pack_into("<I", (ctypes.c_ubyte * _CONTEXT_SIZE).from_address(ctx_orig), _CTX_FLAGS, CONTEXT_FULL)
                if not kernel32.GetThreadContext(thandle, ctypes.c_void_p(ctx_orig)):
                    _raise_last_error("GetThreadContext(main)")
                rip = struct.unpack_from("<Q", (ctypes.c_ubyte * _CONTEXT_SIZE).from_address(ctx_orig), _CTX_RIP)[0]
                if ga_hi and ga_lo <= rip < ga_hi:
                    caught = True
                    self.last_capture_seconds = time.monotonic() - _capture_start
                    self.max_capture_seconds = max(
                        self.max_capture_seconds, self.last_capture_seconds
                    )
                    break
                samples += 1
                mod = self._module_of(rip)
                rip_hist[mod] = rip_hist.get(mod, 0) + 1
                # Ainda não em código do jogo: solta e tenta no próximo instante.
                if kernel32.ResumeThread(thandle) == 0xFFFFFFFF:
                    _raise_last_error("ResumeThread(retry-catch)")
                suspended = False
                time.sleep(0.015)
            if not caught:
                # Diagnóstico: histograma de ONDE a main thread estava (qual módulo) —
                # revela a causa real (ntdll=syscall/espera de rede, UnityPlayer=loop
                # nativo/vsync, win32u=espera de mensagem da GUI). Sem chutes.
                top = ", ".join(
                    f"{name}:{cnt}"
                    for name, cnt in sorted(rip_hist.items(), key=lambda kv: kv[1], reverse=True)[:5]
                )
                raise MemoryReadError(
                    f"main_thread_call[{label}]: main thread não passou por GameAssembly "
                    f"(tela ociosa?) em {catch_timeout_s:.1f}s [amostras={samples}; por módulo: "
                    f"{top}; jogo_morto={self.process_exited()}]"
                )

            # Cópia do contexto com RIP->stub e RSP->nossa stack.
            ctypes.memmove(ctx_mod, ctx_orig, _CONTEXT_SIZE)
            mod_view = (ctypes.c_ubyte * _CONTEXT_SIZE).from_address(ctx_mod)
            struct.pack_into("<Q", mod_view, _CTX_RIP, code)
            struct.pack_into("<Q", mod_view, _CTX_RSP, rsp)
            if not kernel32.SetThreadContext(thandle, ctypes.c_void_p(ctx_mod)):
                _raise_last_error("SetThreadContext(stub)")

            if kernel32.ResumeThread(thandle) == 0xFFFFFFFF:
                _raise_last_error("ResumeThread(stub)")
            suspended = False
            logger.debug("mtcall[%s] capturado (%d amostras, %.2fs); método em execução",
                         label, samples, time.monotonic() - _t_start)

            # Espera o stub sinalizar (a main thread executa o método e estaciona).
            deadline = time.monotonic() + timeout_ms / 1000.0
            done = False
            while time.monotonic() < deadline:
                try:
                    flag_set = self.read(flag_addr, 1)[0] == 1
                except MemoryReadError as read_exc:
                    # A página de flag é NOSSA (VirtualAllocEx neste processo). Se ficou
                    # ILEGÍVEL, o processo está se desmontando = CRASH em curso, mesmo que
                    # process_exited() ainda não tenha confirmado a morte (a detecção corre).
                    # Re-checa algumas vezes com folga e SEMPRE classifica como crash sob
                    # carga (antes, com process_exited()=False, vazava o ReadProcessMemory
                    # cru pro topo e virava "erro genérico vivo=True"). Mantém o erro
                    # original (traz o código Win32) para forense.
                    died = self.process_exited()
                    for _ in range(5):
                        if died:
                            break
                        time.sleep(0.05)
                        died = self.process_exited()
                    raise MemoryReadError(
                        f"main_thread_call[{label}]: cliente MORREU executando o método "
                        f"(página de flag ilegível: {read_exc}; jogo_morto={died}) — crash sob carga"
                    ) from read_exc
                if flag_set:
                    done = True
                    break
                time.sleep(0.005)

            if not done:
                # O método injetado NÃO retornou no prazo. NÃO restauramos o contexto:
                # restaurar (SetThreadContext) com o método em andamento jogava o RIP de
                # volta no meio de código do jogo (com locks/stack em uso) e CORROMPIA/
                # DERRUBAVA o cliente ("fecha do nada"). Em vez disso deixamos a thread
                # seguir o método (ela termina e estaciona no jmp $) e abortamos o relog;
                # o orquestrador reinicia o cliente. As páginas remotas NÃO podem ser
                # liberadas (a thread ainda pode entrar no stub) — vazam de propósito até
                # o cliente ser morto. Restauramos a prioridade (não deixar HIGHEST).
                leak_pages = True
                # Thread presa: marca o reader como irrecuperável para que NENHUM outro
                # main_thread_call tente re-sequestrar essa thread (era o que crashava o
                # jogo "parou de funcionar" — a chamada SEGUINTE re-hijackava a thread
                # ainda presa no método anterior).
                self._stuck = True
                if boosted:
                    kernel32.SetThreadPriority(thandle, orig_priority)
                kernel32.CloseHandle(thandle)
                died_now = self.process_exited()
                logger.warning(
                    "mtcall[%s] método NÃO retornou em %.1fs — abortando SEM restaurar o "
                    "contexto (evita crash); cliente será reiniciado. (jogo_morto=%s)",
                    label, timeout_ms / 1000.0, died_now,
                )
                raise MainThreadStuck(
                    f"main_thread_call[{label}]: método não retornou em {timeout_ms / 1000.0:.0f}s "
                    f"(thread presa; cliente será reiniciado; jogo_morto={died_now})"
                )

            # done=True: a thread está parada no jmp $ do stub -> restaurar é SEGURO.
            if kernel32.SuspendThread(thandle) == 0xFFFFFFFF:
                if self.process_exited():
                    raise MemoryReadError(
                        f"main_thread_call[{label}]: jogo MORREU executando o método "
                        "(SuspendThread no restore falhou; processo encerrado)"
                    )
                _raise_last_error("SuspendThread(restore)")
            suspended = True
            if not kernel32.SetThreadContext(thandle, ctypes.c_void_p(ctx_orig)):
                _raise_last_error("SetThreadContext(restore)")
            if kernel32.ResumeThread(thandle) == 0xFFFFFFFF:
                _raise_last_error("ResumeThread(restore)")
            suspended = False
            logger.debug("mtcall[%s] OK em %.2fs", label, time.monotonic() - _t_start)
            return self.read_ptr(result_addr)
        finally:
            if not leak_pages:
                if suspended:
                    kernel32.ResumeThread(thandle)
                if boosted:
                    kernel32.SetThreadPriority(thandle, orig_priority)
                kernel32.CloseHandle(thandle)
                for page in (data, stack, code):
                    kernel32.VirtualFreeEx(self.handle, ctypes.c_void_p(page), 0, MEM_RELEASE)

    def il2cpp_string_new_remote(self, string_new_fn: int, text: str) -> int:
        """Aloca `text` em UTF-8 no processo e cria um System.String IL2CPP via
        il2cpp_string_new (na main thread, pois aloca memória gerenciada)."""
        if not self.allow_remote_calls:
            raise MemoryReadError("Remote calls are disabled by config.memory.allow_remote_calls")
        payload = text.encode("utf-8") + b"\x00"
        buf = kernel32.VirtualAllocEx(
            self.handle, None, len(payload), MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE
        )
        if not buf:
            _raise_last_error("VirtualAllocEx(il2cpp_string_new payload)")
        try:
            sb = ctypes.create_string_buffer(payload)
            written = ctypes.c_size_t()
            if not kernel32.WriteProcessMemory(
                self.handle, ctypes.c_void_p(buf), sb, len(payload), ctypes.byref(written)
            ) or written.value != len(payload):
                _raise_last_error("WriteProcessMemory(il2cpp_string_new payload)")
            return self.main_thread_call(string_new_fn, buf, label="il2cpp_string_new")
        finally:
            kernel32.VirtualFreeEx(self.handle, ctypes.c_void_p(buf), 0, MEM_RELEASE)

    def il2cpp_object_new(self, object_new_fn: int, klass: int) -> int:
        """Aloca um objeto gerenciado da classe `klass` via il2cpp_object_new (export
        do GameAssembly.dll), na MAIN THREAD (aloca memória GC). Retorna o ponteiro do
        novo objeto. Usado p/ criar um Mega.Coord destino sem mexer na posição viva."""
        if not self.allow_remote_calls:
            raise MemoryReadError("Remote calls are disabled by config.memory.allow_remote_calls")
        if not klass:
            raise MemoryReadError("il2cpp_object_new requires a non-null class pointer")
        return self.main_thread_call(object_new_fn, klass, label="il2cpp_object_new")

    def resolve_export(self, module_base: int, name: str) -> int:
        """Resolve um export C de um módulo lendo o Export Directory do PE em memória.
        Usado p/ achar `il2cpp_string_new` (não está no dump; é símbolo exportado)."""
        target = name.encode("ascii")
        # PE: e_lfanew@0x3C -> NT headers; Optional header magic +0x18; data dir[0]
        # (export) fica em +0x88 (PE32+) a partir do início do Optional Header (+0x18).
        e_lfanew = self.read_int32(module_base + 0x3C)
        nt = module_base + e_lfanew
        export_rva = self.read_int32(nt + 0x18 + 0x70)  # OptionalHeader + DataDirectory[0].VA
        if not export_rva:
            raise MemoryReadError(f"{name}: módulo sem export directory")
        exp = module_base + export_rva
        number_of_names = self.read_int32(exp + 0x18)
        addr_funcs = module_base + self.read_int32(exp + 0x1C)
        addr_names = module_base + self.read_int32(exp + 0x20)
        addr_ordinals = module_base + self.read_int32(exp + 0x24)
        for i in range(number_of_names):
            name_rva = self.read_int32(addr_names + i * 4)
            # lê o nome ASCII terminado em nul
            raw = self.read(module_base + name_rva, len(target) + 1)
            if raw[: len(target)] == target and raw[len(target)] == 0:
                ordinal = int.from_bytes(self.read(addr_ordinals + i * 2, 2), "little")
                func_rva = self.read_int32(addr_funcs + ordinal * 4)
                return module_base + func_rva
        raise MemoryReadError(f"Export {name!r} não encontrado no módulo 0x{module_base:X}")

