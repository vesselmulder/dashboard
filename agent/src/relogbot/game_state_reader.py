from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from .humanize import Humanizer
from .memory_reader import MemoryReadError, MemoryReader
from .offsets import (
    AccountDataOffsets,
    AccountInfoOffsets,
    AccountListOffsets,
    BodyManagerOffsets,
    BodyOffsets,
    CharacterInfoOffsets,
    ChatFrameOffsets,
    CoordOffsets,
    GameOffsets,
    Il2CppDictOffsets,
    GameUIOffsets,
    HelperOptionOffsets,
    Il2CppOffsets,
    LobbyCharacterUiOffsets,
    LobbyUIOffsets,
    LocalCharacterBodyOffsets,
    LoginState,
    LoginUIOffsets,
    MLocationFrameOffsets,
    MLoginUIOffsets,
    ReconnectOffsets,
    SceneHandlerOffsets,
    UserHelperOffsets,
    UserSkillOffsets,
    ServerBaseOffsets,
    ServerEntryOffsets,
    ServerListOffsets,
    UnityButtonOffsets,
    UnityGraphicOffsets,
    UnityInputFieldOffsets,
    UnitySelectableOffsets,
    UnityTextOffsets,
    UnityToggleOffsets,
    UserAccountOffsets,
    UserInventoryOffsets,
    UserPartyOffsets,
    PartyMemberInfoOffsets,
    ViewportOffsets,
    ViewportBodyOffsets,
)


# Camada de leitura sem decisao de UI. Este modulo transforma ponteiros e offsets
# IL2CPP em snapshots de alto nivel: estado do login, servidores, personagens e
# validacao do GameUI. Ele nao deve pular fluxo nem escrever token/session.


@dataclass(frozen=True)
class LoginStateSnapshot:
    """Estado minimo do LoginUI necessario para orientar a automacao."""

    login_ui: int
    state: LoginState
    state_time: float
    login_lock: bool
    active_server_count: int


@dataclass(frozen=True)
class ServerInfo:
    """Entrada de servidor lida de ServerList.List.

    available_flag e locked_flag sao nomes historicos para os dois bools do
    wrapper de servidor. Pela tela observada, a lista visivel usa
    available_flag=True junto com wrapper_int>0; locked_flag nao deve ser usado
    sozinho para decidir clique.
    """

    index: int
    entry_address: int
    server_address: int
    available_flag: bool
    locked_flag: bool
    wrapper_int: int
    ints: dict[str, int]
    strings: dict[str, str | None]

    @property
    def display_name(self) -> str:
        for key in ("string_20", "string_28", "string_30", "string_38", "string_40"):
            value = self.strings.get(key)
            if value:
                return value
        return f"server[{self.index}]"

    @property
    def likely_code(self) -> int | None:
        for key in ("int_18", "int_1c", "int_48", "int_4c", "int_50"):
            value = self.ints.get(key)
            if value is not None:
                return value
        return None


@dataclass(frozen=True)
class CharacterInfo:
    """Entrada de personagem lida de UserAccount.Info.Characters."""

    index: int
    address: int
    account: str | None
    slot: int
    name: str | None
    level: int
    ctl_code: int
    class_code: int
    change_up: int
    guild_status: int


@dataclass(frozen=True)
class LobbyCharacterUiEntry:
    """Item interno de MLobbyUI.BHCBPFAIHAM.

    O wrapper junta o CharacterInfo lido da conta com o GameObject visual
    instanciado na tela. Ele e diagnostico: a acao continua sendo clique real.
    """

    index: int
    wrapper_address: int
    character_address: int
    game_object: int


@dataclass(frozen=True)
class LobbyUiStatus:
    """Ponteiros/estado da tela de personagens antes de clicar em Entrar."""

    lobby_ui: int
    character_entry_button: int
    character_ui_array: int
    selected_index: int | None
    character_ui_entries: tuple[LobbyCharacterUiEntry, ...]


@dataclass(frozen=True)
class GameUiStatus:
    """Ponteiros usados para confirmar que o personagem entrou no jogo."""

    game_ui: int
    chat_frame: int
    location_frame: int
    helper_window: int
    chat_enabled: bool

    @property
    def core_ready(self) -> bool:
        """Confirma entrada no jogo pelos frames principais."""
        return (
            self.game_ui != 0
            and self.chat_frame != 0
            and self.location_frame != 0
            and self.helper_window != 0
        )

    @property
    def ready(self) -> bool:
        """Criterio antigo/estrito: core pronto e ChatFrame habilitado."""
        return self.core_ready and self.chat_enabled


class GameStateReader:
    """Le memoria do processo Unity IL2CPP usando offsets conhecidos."""

    # Layout nativo do Transform (children_off/count_off/backptr_off): são offsets de
    # struct do build do jogo — IDÊNTICOS em todo processo da mesma versão. Cacheamos
    # no nível da classe para não re-calibrar (≈4 main_thread_call) a cada relog. Só
    # guardamos o dict de sucesso; falha transitória NÃO é cacheada (cada instância
    # tenta de novo). Reseta naturalmente quando o agente reinicia.
    _TF_LAYOUT_CACHE: dict | None = None

    def __init__(self, config: Any, logger: Any, pid: int) -> None:
        self.config = config
        self.logger = logger
        self.pid = pid
        self._last_logged_state: LoginState | None = None
        self._string_new_fn: int | None = None  # cache do export il2cpp_string_new
        self._il2cpp_exports: dict[str, int] = {}  # cache de exports il2cpp resolvidos
        self._byte_array_klass: int = 0  # cache do klass IL2CPP de byte[] (pacote de party)
        # Layout nativo do Transform p/ ler filhos por memória pura (sem centenas de
        # main_thread_call). Auto-calibrado e VERIFICADO contra GetChild; None=não
        # tentado, False=falhou (usa o caminho por método), dict=ok. Herda o cache de
        # classe (calibrado num relog anterior) p/ pular a calibração quando já temos.
        self._tf_layout: dict | None | bool = GameStateReader._TF_LAYOUT_CACHE
        self._server_button_type: int | None = None  # System.Type cacheados (estáveis)
        self._server_text_type: int = 0
        # Humaniza os tempos do fluxo por memória (pausas/jitter entre os passos);
        # reusa a mesma config humanization.* do caminho físico.
        self.human = Humanizer(config)
        # O modo de UI por memória (sem monitor) exige escrita + chamadas remotas;
        # ligá-lo implica habilitar esses acessos, sem precisar setá-los à mão.
        memory_ui = bool(config.get("input.memory_ui.enabled", False))
        self.memory = MemoryReader(
            pid=pid,
            allow_write=bool(config.get("memory.allow_write", False)) or memory_ui,
            allow_remote_calls=bool(config.get("memory.allow_remote_calls", False)) or memory_ui,
        )
        module_name = config.get("memory.gameassembly_module", "GameAssembly.dll")
        module = self.memory.module(module_name)
        self.gameassembly_base = module.base_address
        self.logger.info(
            "%s base=0x%X size=0x%X", module.name, module.base_address, module.size
        )

    def __enter__(self) -> "GameStateReader":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.memory.close()

    def type_info_class(self, type_name: str) -> int:
        """Resolve TypeInfo: base(GameAssembly.dll) + RVA -> Il2CppClass*."""
        type_info_rvas = self.config.get("memory.type_info_rvas", {}) or {}
        rva = int(type_info_rvas.get(type_name, 0) or 0)
        if not rva:
            raise MemoryReadError(f"Missing TypeInfo RVA for {type_name}")
        address = self.gameassembly_base + rva
        klass = self.memory.read_ptr(address)
        if not klass:
            raise MemoryReadError(f"{type_name}_TypeInfo is null at 0x{address:X}")
        return klass

    def static_fields(self, type_name: str) -> int:
        """Le Il2CppClass.static_fields para acessar campos static da classe."""
        klass = self.type_info_class(type_name)
        static_fields = self.memory.read_ptr(klass + Il2CppOffsets.CLASS_STATIC_FIELDS)
        if not static_fields:
            raise MemoryReadError(f"{type_name}.static_fields is null")
        return static_fields

    def static_instance(self, type_name: str) -> int:
        """Le o primeiro campo static, usado por MLoginUI.Instance/Game.Instance."""
        fields = self.static_fields(type_name)
        return self.memory.read_ptr(fields + Il2CppOffsets.STATIC_INSTANCE)

    def method_address(self, method_name: str) -> int:
        """Resolve metodo por RVA. Usado somente se chamadas remotas forem habilitadas."""
        method_rvas = self.config.get("memory.method_rvas", {}) or {}
        rva = int(method_rvas.get(method_name, 0) or 0)
        if not rva:
            raise MemoryReadError(f"Missing method RVA for {method_name}")
        return self.gameassembly_base + rva

    def read_mloginui_instance(self) -> int:
        """Tenta achar MLoginUI.Instance; fallback em Game._LoginUI."""
        try:
            instance = self.static_instance("Mega.MLoginUI")
            if instance:
                return instance
        except MemoryReadError:
            pass

        try:
            game = self.read_game_instance()
            if game:
                return self.memory.read_ptr(game + GameOffsets.LOGIN_UI)
        except MemoryReadError:
            pass
        return 0

    def read_game_instance(self) -> int:
        return self.static_instance("Mega.Game")

    def wait_for_game_instance(self, timeout: float) -> int:
        """Espera Mega.Game.Instance estar legivel antes de inspecionar campos.

        GameAssembly.dll pode aparecer alguns segundos antes de IL2CPP terminar
        de inicializar TypeInfo/static_fields. Sem esta espera, o inspect tenta
        ler enderecos temporariamente invalidos e gera Win32 error 299.
        """
        deadline = time.monotonic() + timeout
        last_error = None
        last_log = 0.0
        while time.monotonic() < deadline:
            try:
                instance = self.read_game_instance()
                if instance:
                    self.logger.info("Mega.Game.Instance=0x%X", instance)
                    return instance
            except MemoryReadError as exc:
                last_error = exc
            now = time.monotonic()
            if now - last_log >= 5:
                self.logger.info("Waiting for Mega.Game.Instance...")
                last_log = now
            time.sleep(self.poll_interval)
        raise TimeoutError(f"Timed out waiting for Mega.Game.Instance ({last_error})")

    def read_game_field_ptr(self, offset: int) -> int:
        """Le um ponteiro dentro de Mega.Game pelo offset informado."""
        game = self.read_game_instance()
        if not game:
            return 0
        return self.memory.read_ptr(game + offset)

    def read_connection_state(self) -> int | None:
        """Le Mega.Game._Reconnect.<estado> (enum de conexao). best-effort."""
        try:
            reconnect = self.read_game_field_ptr(GameOffsets.RECONNECT)
            if not reconnect:
                return None
            return self.memory.read_int32(reconnect + ReconnectOffsets.STATE)
        except MemoryReadError:
            return None

    def read_ui_text(self, text_object_ptr: int) -> str | None:
        """Le o texto de um UnityEngine.UI.Text (Text* -> m_Text -> string)."""
        if not text_object_ptr:
            return None
        try:
            string_ptr = self.memory.read_ptr(text_object_ptr + UnityTextOffsets.M_TEXT)
            if not string_ptr:
                return None
            return self.memory.read_il2cpp_string(string_ptr)
        except MemoryReadError:
            return None

    def read_login_state(self) -> LoginStateSnapshot:
        """Le LoginUI.CurrentState e campos auxiliares do objeto MLoginUI."""
        login_ui = self.read_mloginui_instance()
        if not login_ui:
            raise MemoryReadError("MLoginUI.Instance not found")
        raw_state = self.memory.read_int32(login_ui + LoginUIOffsets.CURRENT_STATE)
        state = LoginState(raw_state) if raw_state in set(item.value for item in LoginState) else LoginState.NONE
        return LoginStateSnapshot(
            login_ui=login_ui,
            state=state,
            state_time=self.memory.read_float(login_ui + LoginUIOffsets.CURRENT_STATE_TIME),
            login_lock=self.memory.read_bool(login_ui + LoginUIOffsets.LOGIN_LOCK),
            active_server_count=self.memory.read_int32(
                login_ui + LoginUIOffsets.SERVER_LIST_ACTIVE_COUNT
            ),
        )

    def read_account_list_another_button(self) -> int:
        """Le MLoginUI.AccountListAnotherButton para diagnostico/validacao."""
        login_ui = self.read_mloginui_instance()
        if not login_ui:
            return 0
        return self.memory.read_ptr(login_ui + MLoginUIOffsets.ACCOUNT_LIST_ANOTHER_BUTTON)

    def read_remember_toggle(self) -> tuple[int, bool | None]:
        """Le o checkbox 'Lembrar de mim' (Toggle.m_IsOn) do formulario de login.

        Retorna (ponteiro_do_toggle, estado). estado=None se nao deu para ler.
        Este e o estado VISUAL real do checkbox, ao contrario de
        LoginUI.LoginRemember, que nao acompanha o toggle de forma confiavel.
        """
        login_ui = self.read_mloginui_instance()
        if not login_ui:
            return 0, None
        toggle = self.memory.read_ptr(login_ui + MLoginUIOffsets.LOGIN_FORM_REMEMBER_TOGGLE)
        if not toggle:
            return 0, None
        try:
            is_on = bool(self.memory.read_bool(toggle + UnityToggleOffsets.IS_ON))
        except MemoryReadError:
            return toggle, None
        return toggle, is_on

    def read_account_list_another_ui_refs(self) -> dict[str, int]:
        """Le ponteiros do botao ate o RectTransform gerenciado.

        Isto confirma que estamos olhando o botao certo. A posicao exata na tela
        ainda nao fica nesses campos: o RectTransform wrapper guarda so o ponteiro
        nativo do Unity em Object.m_CachedPtr.
        """
        button = self.read_account_list_another_button()
        target_graphic = 0
        rect_transform = 0
        native_rect_transform = 0
        if button:
            target_graphic = self.memory.read_ptr(
                button + UnitySelectableOffsets.TARGET_GRAPHIC
            )
        if target_graphic:
            rect_transform = self.memory.read_ptr(
                target_graphic + UnityGraphicOffsets.RECT_TRANSFORM
            )
        if rect_transform:
            native_rect_transform = self.memory.read_ptr(
                rect_transform + Il2CppOffsets.OBJECT_CACHED_PTR
            )
        return {
            "button": button,
            "target_graphic": target_graphic,
            "rect_transform": rect_transform,
            "native_rect_transform": native_rect_transform,
        }

    def read_saved_account_count(self) -> int | None:
        """Conta contas salvas em Game._AccountList.AccountData.List."""
        account_list = self.read_game_field_ptr(GameOffsets.ACCOUNT_LIST)
        if not account_list:
            return None
        account_data = self.memory.read_ptr(account_list + AccountListOffsets.ACCOUNT_DATA)
        if not account_data:
            return None
        account_info_list = self.memory.read_ptr(account_data + AccountDataOffsets.LIST)
        if not account_info_list:
            return 0
        size = self.memory.read_int32(account_info_list + Il2CppOffsets.LIST_SIZE)
        if size < 0 or size > 512:
            raise MemoryReadError(f"Invalid saved account count {size}")
        return size

    # ── acionamento de UI por memória (executor na main thread) ─────────────────
    # O cliente Unity ignora mensagens de janela (Raw Input); para rodar sem
    # monitor, acionamos a UI direto na memória, sempre pela main thread
    # (MemoryReader.main_thread_call) para não crashar.

    def il2cpp_string_new(self, text: str) -> int:
        """Cria um System.String IL2CPP com `text` e retorna o ponteiro.

        Resolve `il2cpp_string_new` (export do GameAssembly.dll, cacheado), aloca
        o texto UTF-8 no processo e cria a string pela main thread (aloca GC).
        """
        if self._string_new_fn is None:
            self._string_new_fn = self.memory.resolve_export(
                self.gameassembly_base, "il2cpp_string_new"
            )
        return self.memory.il2cpp_string_new_remote(self._string_new_fn, text)

    def set_input_text(
        self, input_field_ptr: int, text: str, verify: bool = True, attempts: int = 3
    ) -> None:
        """InputField.set_text(text) por memória (seta o campo e dispara eventos).

        VERIFICA o m_Text depois de setar e RE-TENTA se divergir. Motivo: a string
        criada por il2cpp_string_new ainda NÃO está rooted entre a criação e o set_text;
        se o GC rodar nesse meio (mais provável agora, com as alocações do parking), ela
        é coletada e a memória reusada por OUTRA string (ex.: um keyword de shader como
        '0_MODE_0') -> o chat acabava mandando lixo. Conferir + re-tentar evita isso;
        se não confirmar em `attempts`, lança (o chamador NÃO deve enviar)."""
        if not input_field_ptr:
            raise MemoryReadError("InputField pointer is null")
        fn = self.method_address("UnityEngine.UI.InputField.set_text")
        got = ""
        for i in range(max(1, attempts)):
            str_ptr = self.il2cpp_string_new(text)
            self.memory.main_thread_call(fn, input_field_ptr, str_ptr, label="InputField.set_text")
            if not verify:
                return
            try:
                got = self.read_input_field_text(input_field_ptr)
            except MemoryReadError:
                got = "<ilegível>"
            if got == text:
                return
            self.logger.warning(
                "InputField.set_text divergiu (esperado=%r, lido=%r) — re-tentando %d/%d (provável GC).",
                text, got, i + 1, attempts,
            )
        raise MemoryReadError(
            f"InputField.set_text não confirmou o texto após {attempts} tentativas (lido={got!r})"
        )

    def set_toggle(self, toggle_ptr: int, value: bool) -> None:
        """Toggle.set_isOn(value) por memória."""
        if not toggle_ptr:
            raise MemoryReadError("Toggle pointer is null")
        fn = self.method_address("UnityEngine.UI.Toggle.set_isOn")
        self.memory.main_thread_call(fn, toggle_ptr, 1 if value else 0, label="Toggle.set_isOn")

    def press_button(self, button_ptr: int, label: str = "button") -> bool:
        """Button.Press() por memória, na main thread."""
        if not button_ptr:
            self.logger.warning("Button pointer is null (%s)", label)
            return False
        fn = self.method_address("UnityEngine.UI.Button.Press")
        self.logger.info("Memory Button.Press %s: button=0x%X", label, button_ptr)
        self.memory.main_thread_call(fn, button_ptr, label=f"Button.Press {label}")
        return True

    def read_input_field_text(self, input_field_ptr: int) -> str:
        """Lê InputField.m_Text (para conferir o set_text)."""
        if not input_field_ptr:
            return ""
        ptr = self.memory.read_ptr(input_field_ptr + UnityInputFieldOffsets.M_TEXT)
        return self.memory.read_il2cpp_string(ptr, 128) if ptr else ""

    def press_account_list_another_button(self) -> bool:
        """Aciona "Outra Conta" por memória (Button.Press na main thread)."""
        return self.press_button(
            self.read_account_list_another_button(), "AccountListAnotherButton"
        )

    # ── traversal de UI por memória (achar Button/Text de linhas/cards instanciados) ──
    def _il2cpp_export(self, name: str) -> int:
        """Resolve (e cacheia) um export do GameAssembly.dll por nome (estável)."""
        cache = self._il2cpp_exports
        if name not in cache:
            cache[name] = self.memory.resolve_export(self.gameassembly_base, name)
        return cache[name]

    def _type_object_of(self, sample_ptr: int) -> int:
        """System.Type da classe de um objeto IL2CPP (para Component.GetComponent)."""
        klass = self._mt(self._il2cpp_export("il2cpp_object_get_class"), sample_ptr,
                         label="il2cpp_object_get_class")
        il2type = self._mt(self._il2cpp_export("il2cpp_class_get_type"), klass,
                           label="il2cpp_class_get_type")
        return self._mt(self._il2cpp_export("il2cpp_type_get_object"), il2type,
                        label="il2cpp_type_get_object")

    def _mt(self, fn: int, *args: int, retries: int = 3, label: str = "mt") -> int:
        """main_thread_call resiliente: getters de UI são idempotentes, então um
        timeout ocasional (main thread momentaneamente ocupada) é re-tentado."""
        last: Exception | None = None
        for attempt in range(retries):
            try:
                return self.memory.main_thread_call(fn, *args, label=label)
            except MemoryReadError as exc:
                last = exc
                if "timed out" not in str(exc):
                    raise
                time.sleep(0.2 * (attempt + 1))
        raise last  # type: ignore[misc]

    def _transform_of(self, game_object_ptr: int) -> int:
        return self._mt(self.method_address("UnityEngine.GameObject.get_transform"), game_object_ptr)

    def _child_count(self, transform_ptr: int) -> int:
        return int(self._mt(self.method_address("UnityEngine.Transform.get_childCount"), transform_ptr))

    def _get_child(self, transform_ptr: int, index: int) -> int:
        return self._mt(self.method_address("UnityEngine.Transform.GetChild"), transform_ptr, index)

    def _object_name(self, obj_ptr: int) -> str:
        try:
            str_ptr = self._mt(self.method_address("UnityEngine.Object.get_name"), obj_ptr)
            return self.memory.read_il2cpp_string(str_ptr, 64) if str_ptr else ""
        except MemoryReadError:
            return ""

    def _get_component(self, component_or_go_ptr: int, type_object_ptr: int) -> int:
        """Component.GetComponent(Type) — usar o RVA EXATO do overload (Type), pois o
        genérico GetComponent<T>()/GetComponent(string) crasha com este argumento.
        Aceita qualquer Component (ex.: o Transform da linha) como `this`."""
        return self._mt(
            self.method_address("UnityEngine.Component.GetComponent"),
            component_or_go_ptr,
            type_object_ptr,
        )

    # ── travessia de filhos por MEMÓRIA PURA (rápida em telas ociosas) ───────────
    def _calibrate_tf_layout(self, sample_transform: int) -> bool:
        """Descobre, no Transform NATIVO, o offset do array de filhos e o offset do
        ponteiro de volta para o objeto gerenciado — VERIFICANDO contra GetChild.

        Faz só ~3 main_thread_call (uma vez por sessão). Com isso, ler os filhos vira
        ReadProcessMemory puro (sem catch da main thread). Se não conferir, retorna
        False e o chamador usa o caminho por método (GetChild). Layout do array de
        filhos: dynamic_array {begin, end, ...} (count=(end-begin)/8)."""
        if self._tf_layout is not None:
            return bool(self._tf_layout)
        self._tf_layout = False
        try:
            native = self.memory.read_ptr(sample_transform + Il2CppOffsets.OBJECT_CACHED_PTR)
            count = self._child_count(sample_transform)
            if not native or count < 1:
                return False
            sample = min(count, 3)
            managed = [self._get_child(sample_transform, i) for i in range(sample)]
            native_kids = [self.memory.read_ptr(m + Il2CppOffsets.OBJECT_CACHED_PTR) for m in managed]
            if not all(native_kids):
                return False
            # offset do array de filhos: begin tal que begin[0]==native_kids[0] (e [1]).
            children_off = None
            for off in range(0x8, 0x400, 8):
                begin = self.memory.read_ptr(native + off)
                if not begin or begin < 0x10000:
                    continue
                try:
                    if self.memory.read_ptr(begin) != native_kids[0]:
                        continue
                    if sample > 1 and self.memory.read_ptr(begin + 8) != native_kids[1]:
                        continue
                except MemoryReadError:
                    continue
                children_off = off
                break
            if children_off is None:
                return False
            # offset do count (int32) perto do begin. O dynamic_array do Unity não é
            # begin/end aqui — o count fica logo após o begin (medido: begin@+0x70,
            # count@+0x80). Procura um int32 == count nas posições seguintes.
            count_off = None
            for delta in (0x8, 0x10, 0x18, 0x20):
                try:
                    if self.memory.read_int32(native + children_off + delta) == count:
                        count_off = children_off + delta
                        break
                except MemoryReadError:
                    continue
            if count_off is None:
                return False
            # offset do ponteiro de volta (nativo -> gerenciado) no objeto nativo.
            backptr_off = None
            for off in range(0x0, 0x40, 8):
                try:
                    if self.memory.read_ptr(native_kids[0] + off) != managed[0]:
                        continue
                    if sample > 1 and self.memory.read_ptr(native_kids[1] + off) != managed[1]:
                        continue
                except MemoryReadError:
                    continue
                backptr_off = off
                break
            if backptr_off is None:
                return False
            self._tf_layout = {
                "children_off": children_off,
                "count_off": count_off,
                "backptr_off": backptr_off,
            }
            GameStateReader._TF_LAYOUT_CACHE = self._tf_layout  # reusa nos próximos relogs
            self.logger.info(
                "Layout de Transform calibrado (children_off=0x%X count_off=0x%X "
                "backptr_off=0x%X) — travessia por memória pura ativada.",
                children_off, count_off, backptr_off,
            )
            return True
        except MemoryReadError as exc:
            self.logger.info("Calibração de Transform falhou (%s); usando GetChild.", exc)
            return False

    def _raw_children(self, transform: int) -> list[int] | None:
        """Filhos (transforms gerenciados) por memória pura. None se não calibrado."""
        if not isinstance(self._tf_layout, dict):
            return None
        try:
            native = self.memory.read_ptr(transform + Il2CppOffsets.OBJECT_CACHED_PTR)
            if not native:
                return None
            begin = self.memory.read_ptr(native + self._tf_layout["children_off"])
            count = self.memory.read_int32(native + self._tf_layout["count_off"])
            if not begin or count < 0 or count > 4096:
                return None
            out: list[int] = []
            for i in range(count):
                nchild = self.memory.read_ptr(begin + i * 8)
                managed = self.memory.read_ptr(nchild + self._tf_layout["backptr_off"]) if nchild else 0
                out.append(managed)
            return out
        except MemoryReadError:
            return None

    def _find_descendants_named(
        self, root_transform: int, name: str, max_depth: int = 6, limit: int = 200
    ) -> list[int]:
        """Coleta (em ordem) os transforms descendentes cujo GameObject tem este nome."""
        out: list[int] = []

        def walk(t: int, depth: int) -> None:
            if depth > max_depth or not t or len(out) >= limit:
                return
            # Filhos por memória pura quando calibrado (evita um GetChild por nó);
            # senão, GetChild por método.
            kids = self._raw_children(t)
            if kids is None:
                try:
                    n = self._child_count(t)
                except MemoryReadError:
                    return
                kids = [self._get_child(t, i) for i in range(min(n, 80))]
            for child in kids:
                if not child:
                    continue
                if self._object_name(child) == name:
                    out.append(child)
                else:
                    walk(child, depth + 1)

        walk(root_transform, 0)
        return out

    def ensure_remember_unchecked(self) -> None:
        """Garante o "Lembrar de mim" DESMARCADO (idempotente): desmarca se estiver
        marcado, não faz nada se já estiver desmarcado."""
        toggle, is_on = self.read_remember_toggle()
        if toggle and is_on:
            self.logger.info('Desmarcando "Lembrar de mim".')
            self.set_toggle(toggle, False)

    def login_via_memory(self, username: str, password: str) -> None:
        """Preenche usuário/senha, DESMARCA "Lembrar de mim" e pressiona Entrar —
        tudo por memória. Pré-condição: o formulário de login estar visível — em geral
        LoginState.LOGIN_FORM, mas com 0 contas salvas ele aparece dentro do estado
        LOGIN (lê os InputFields do MLoginUI direto, não depende do CurrentState)."""
        login_ui = self.read_mloginui_instance()
        if not login_ui:
            raise MemoryReadError("MLoginUI.Instance not found")
        user_input = self.memory.read_ptr(login_ui + MLoginUIOffsets.LOGIN_FORM_USERNAME_INPUT)
        pass_input = self.memory.read_ptr(login_ui + MLoginUIOffsets.LOGIN_FORM_PASSWORD_INPUT)
        enter = self.memory.read_ptr(login_ui + MLoginUIOffsets.LOGIN_FORM_ENTER_BUTTON)
        focus = float(self.config.get("input.field_focus_delay_seconds", 0.25) or 0.25)
        # Tempos humanos entre os passos (não digita char-a-char, mas não é mais 0s):
        # reação ao ver o form, pausa de "foco" entre campos, reação antes de Entrar.
        self.human.sleep_reaction()
        self.set_input_text(user_input, username)
        self.human.sleep(focus)
        self.set_input_text(pass_input, password)
        self.human.sleep(focus)
        # "Lembrar de mim" vem marcado por padrão; sempre deixamos desmarcado.
        self.ensure_remember_unchecked()
        self.human.sleep_reaction()
        self.press_button(enter, "LoginFormEnterButton")

    def _read_row_label(self, row: int, text_type: int) -> str:
        """Texto do Label de uma linha. Rápido: tenta os filhos por memória pura
        (raw) e lê o m_Text do primeiro Text encontrado; cai no caminho por método."""
        if not text_type:
            return ""
        kids = self._raw_children(row)
        if kids is None:
            # caminho por método (lento) — só quando a travessia crua não calibrou
            for label in self._find_descendants_named(row, "Label", max_depth=3, limit=1):
                comp = self._get_component(label, text_type)
                if comp:
                    ptr = self.memory.read_ptr(comp + UnityTextOffsets.M_TEXT)
                    return self.memory.read_il2cpp_string(ptr, 64) if ptr else ""
            return ""

        def read_text(child: int) -> str:
            comp = self._get_component(child, text_type) if child else 0
            if not comp:
                return ""
            ptr = self.memory.read_ptr(comp + UnityTextOffsets.M_TEXT)
            return self.memory.read_il2cpp_string(ptr, 64) if ptr else ""

        # O Label costuma ser um índice fixo do card (Mask, Border×2, Hover, Press,
        # Label=5, ProgressBar). Tenta esse primeiro (1 chamada); senão, varre.
        label_hint = int(self.config.get("input.server_list.label_child_index", 5) or 5)
        if 0 <= label_hint < len(kids):
            txt = read_text(kids[label_hint])
            if txt:
                return txt
        for child in kids:
            txt = read_text(child)
            if txt:
                return txt
        return ""

    def _fast_server_rows(self, panel_tf: int) -> list[int] | None:
        """Linhas de servidor por MEMÓRIA PURA. Percorre a subárvore do painel lendo
        os filhos via memória (rápido) e devolve os filhos do transform com MAIS
        filhos — o "content" do ScrollRect onde ficam as linhas instanciadas. None se
        não calibrado (o chamador cai no método por GetChild)."""
        if not isinstance(self._tf_layout, dict) or not panel_tf:
            return None
        best_kids: list[int] = []
        stack: list[tuple[int, int]] = [(panel_tf, 0)]
        visited = 0
        while stack and visited < 4000:
            node, depth = stack.pop()
            visited += 1
            if depth > 8:
                continue
            kids = self._raw_children(node)
            if not kids:
                continue
            real = [k for k in kids if k]
            if len(real) > len(best_kids):
                best_kids = real
            for k in real:
                stack.append((k, depth + 1))
        return best_kids if len(best_kids) >= 3 else None

    def select_server_by_memory(
        self, matcher: "Callable[[str], bool]", target_index: int | None = None
    ) -> bool:
        """Seleciona um servidor por memória. Tenta a travessia por MEMÓRIA PURA
        (auto-calibrada) com press direto pelo `target_index` (rank visível) e
        cross-check do Label; se não casar, varre os Labels; e por fim cai no caminho
        por método (GetChild + nome). `matcher(label)->bool` decide o alvo."""
        login_ui = self.read_mloginui_instance()
        if not login_ui:
            raise MemoryReadError("MLoginUI.Instance not found")
        template = self.memory.read_ptr(login_ui + MLoginUIOffsets.SERVER_LIST_ITEM)
        panel = self.memory.read_ptr(login_ui + MLoginUIOffsets.SERVER_LIST_PANEL)
        if not template or not panel:
            raise MemoryReadError("ServerListItem/Panel pointer is null")
        panel_tf = self._transform_of(panel)
        self._calibrate_tf_layout(panel_tf)  # uma vez
        if self._server_button_type is None:
            self._server_button_type = self._type_object_of(template)
            logged_as = self.memory.read_ptr(login_ui + MLoginUIOffsets.LOGGED_AS_TEXT)
            self._server_text_type = self._type_object_of(logged_as) if logged_as else 0
        button_type, text_type = self._server_button_type, self._server_text_type

        def press(row: int, label: str) -> bool:
            button = self._get_component(row, button_type)
            self.logger.info("Servidor casado: label=%r button=0x%X", label, button or 0)
            self.human.sleep_reaction()
            ok = self.press_button(button, f"server[{label}]")
            self.human.sleep(float(self.config.get("input.click_delay_seconds", 0.15) or 0.15))
            return ok

        def try_rows(rows: list[int], use_index: bool) -> bool:
            if use_index and target_index is not None and 0 <= target_index < len(rows):
                label = self._read_row_label(rows[target_index], text_type)
                if matcher(label):
                    return press(rows[target_index], label)
                self.logger.info("Índice %s não casou (label=%r); varrendo os Labels.",
                                 target_index, label)
            for row in rows:
                label = self._read_row_label(row, text_type)
                if matcher(label):
                    return press(row, label)
            return False

        # 1) Caminho rápido (memória pura), com press por índice.
        fast = self._fast_server_rows(panel_tf)
        if fast:
            self.logger.info("Linhas de servidor: %d (memória pura).", len(fast))
            if try_rows(fast, use_index=True):
                return True
            self.logger.info("Caminho rápido não casou; caindo no caminho por método.")
        # 2) Fallback: varredura da árvore por método (GetChild + nome).
        method_rows = self._find_descendants_named(panel_tf, "Item(Clone)")
        self.logger.info("Linhas de servidor: %d (caminho por método).", len(method_rows))
        if try_rows(method_rows, use_index=False):
            return True
        self.logger.warning("Nenhuma linha de servidor casou com o critério.")
        return False

    def select_character_by_memory(self, slot: int) -> bool:
        """Seleciona e ENTRA com o personagem do `slot` por memória. Se o card já está
        pré-selecionado (MLobbyUI.SelectedIndex == card), um único Press entra; senão,
        um Press seleciona e um segundo entra. Pré: lobby carregado (read_characters>0).

        NÃO faz nenhuma chamada extra à main thread após o Press de entrada (a transição
        de cena estaria em curso — chamar a main thread nesse instante derruba o jogo)."""
        # Lobby cheio (ex.: 10 personagens) fica OCUPADO renderizando os modelos logo após
        # entrar -> a main thread custa a ser capturada e o hijack (GetComponent/press)
        # pega a thread ocupada e DERRUBA o cliente. Espera o lobby assentar ANTES de
        # resolver/pressionar (os ponteiros do card são lidos DEPOIS, já frescos).
        settle = float(self.config.get("automation.memory_ui_lobby_settle_seconds", 4.0) or 0)
        if settle > 0:
            self.logger.info("Aguardando %.1fs o lobby (modelos dos personagens) assentar.", settle)
            time.sleep(settle)
        status = self.read_lobby_ui_status()
        if not status.lobby_ui:
            raise MemoryReadError("MLobbyUI not found")
        # Mapeia slot -> índice do card no array de UI do lobby.
        card_index = None
        for entry in status.character_ui_entries:
            if not entry.character_address:
                continue
            entry_slot = self.memory.read_int32(entry.character_address + CharacterInfoOffsets.SLOT)
            if entry_slot == slot:
                card_index = entry.index
                break
        if card_index is None:
            self.logger.warning("Slot %s não encontrado entre os cards do lobby.", slot)
            return False
        entry = status.character_ui_entries[card_index]
        if not entry.game_object:
            self.logger.warning("Card do slot %s sem GameObject.", slot)
            return False
        button_type = self._type_object_of(status.character_entry_button)
        card_transform = self._transform_of(entry.game_object)
        card_button = self._get_component(card_transform, button_type)
        if not card_button:
            self.logger.warning("Não achei o Button do card do slot %s.", slot)
            return False

        # Entrada adaptativa e à prova de crash: o card pode entrar com 1 clique (já
        # pré-selecionado), 2 cliques (selecionar + entrar) ou via o botão Entrar
        # dedicado — e isso varia. Em vez de adivinhar, pressionamos e VERIFICAMOS se
        # a entrada começou (GameUI surgindo); só pressionamos de novo se NÃO começou
        # (nunca durante a transição de cena, que é o que derruba o jogo).
        self.logger.info("Selecionando/entrando card slot=%s (index=%s, sel=%s).",
                         slot, card_index, status.selected_index)
        self.human.sleep_reaction()  # reação antes de selecionar o personagem
        self.press_button(card_button, f"character[{slot}]")
        if self._wait_entry_started(2.0):
            return True
        # Recuperação: só pressiona de novo se AINDA estamos no lobby (entrada não
        # começou). Se o lobby já saiu, a transição está em curso — pressionar agora
        # DERRUBA o jogo (era a causa do "crash ao selecionar personagem"); então só
        # aguardamos o GameUI. O `_lobby_present` é leitura pura (seguro na transição) e
        # é checado IMEDIATAMENTE antes de cada press para minimizar a janela de corrida.
        if status.character_entry_button:
            self.human.sleep_reaction()  # gap humano entre selecionar e entrar
            if not self._lobby_present():
                self.logger.info("Entrada já em curso (lobby saiu); aguardando GameUI sem pressionar.")
                return self._wait_entry_started(10.0)
            self.press_button(status.character_entry_button, "CharacterEntryButton")
            if self._wait_entry_started(3.0):
                return True
        # Último recurso: 2º clique no card — também só se ainda no lobby.
        self.human.sleep_reaction()
        if not self._lobby_present():
            self.logger.info("Entrada já em curso (lobby saiu); aguardando GameUI sem pressionar.")
            return self._wait_entry_started(10.0)
        self.press_button(card_button, f"character_enter[{slot}]")
        return self._wait_entry_started(8.0)

    def _lobby_present(self) -> bool:
        """True se a tela de personagens (MLobbyUI) ainda existe = a entrada NÃO começou.

        Só leitura pura (sem main_thread_call) -> seguro durante a transição de cena.
        Quando a entrada começa, a cena do lobby descarrega e LOBBY_UI vira 0; nesse
        ponto NÃO se deve pressionar nada (pressionar durante a transição derruba o jogo)."""
        try:
            return bool(self.read_game_field_ptr(GameOffsets.LOBBY_UI))
        except MemoryReadError:
            return False  # ilegível = saindo do lobby/transição -> não pressionar

    def _wait_entry_started(self, timeout: float) -> bool:
        """True quando a entrada no jogo começou (GameUI instanciado). Só leitura de
        memória (sem main_thread_call) — seguro durante a transição de cena.

        Diagnóstico: se o PROCESSO MORRER durante a espera, o press de entrada no
        personagem crashou o jogo (ponto de crash mais reportado) — loga e aborta."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.memory.process_exited():
                self.logger.warning(
                    "Jogo MORREU durante a entrada no personagem (após o Press do card) — "
                    "crash na transição de cena."
                )
                return False
            try:
                if self.read_game_field_ptr(GameOffsets.GAME_UI):
                    return True
            except MemoryReadError:
                pass
            time.sleep(0.2)
        return False

    def read_helper_enabled(self) -> bool:
        """True se o Helper de farm está ligado (UserHelper.<enabled flag>)."""
        try:
            game = self.read_game_instance()
            player = self.memory.read_ptr(game + GameOffsets.PLAYER) if game else 0
            helper = self.memory.read_ptr(player + LocalCharacterBodyOffsets.HELPER) if player else 0
            if not helper:
                return False
            return bool(self.memory.read_bool(helper + UserHelperOffsets.ENABLED_FLAG))
        except MemoryReadError:
            return False

    def start_helper_via_memory(self) -> bool:
        """Liga o Helper de farm por memória (equivalente à tecla HOME).

        Chama UserHelper.EnableHelper (Game._Player.Helper) na main thread — o método
        que ativa o Helper e mostra "Helper is enabled". Idempotente (se já ligado,
        permanece). Pré: skills carregadas (ver wait_for_skills_loaded; sem skill o
        jogo recusa com "set a skill before activating"). Confirma pelo flag
        UserHelper.ENABLED_FLAG. Retorna True se o Helper ficou ligado."""
        game = self.read_game_instance()
        player = self.memory.read_ptr(game + GameOffsets.PLAYER) if game else 0
        helper = self.memory.read_ptr(player + LocalCharacterBodyOffsets.HELPER) if player else 0
        if not helper:
            self.logger.warning("UserHelper nulo; não dá para ligar o Helper por memória.")
            return False
        if self.memory.read_bool(helper + UserHelperOffsets.ENABLED_FLAG):
            self.logger.info("Helper já estava ligado.")
            return True
        self.logger.info("Ligando o Helper por memória (UserHelper.EnableHelper)...")
        self.human.sleep_reaction()  # reação antes de acionar o Helper
        self.memory.main_thread_call(self.method_address("UserHelper.EnableHelper"), helper,
                                     label="UserHelper.EnableHelper")
        self.human.sleep_floor(0.3)  # confirma o efeito (com jitter humano)
        enabled = bool(self.memory.read_bool(helper + UserHelperOffsets.ENABLED_FLAG))
        if enabled:
            self.logger.info("Helper ligado (flag confirmada).")
        else:
            self.logger.warning("Helper não confirmou ligado após EnableHelper.")
        return enabled

    def press_helper_start_button(self) -> bool:
        """Inicia o Helper SIMULANDO O CLIQUE no HelperStartButton (Button.Press), em
        vez de forçar UserHelper.EnableHelper. Isso passa pela VALIDAÇÃO do jogo: em
        mapa de farm o Helper liga; em SAFEZONE o jogo RECUSA (o Helper não liga).
        Confirma pelo flag UserHelper.ENABLED_FLAG. Retorna True se o Helper ficou
        ligado (False em safezone/recusa — esperado, não é erro)."""
        game = self.read_game_instance()
        player = self.memory.read_ptr(game + GameOffsets.PLAYER) if game else 0
        helper = self.memory.read_ptr(player + LocalCharacterBodyOffsets.HELPER) if player else 0
        if helper and self.memory.read_bool(helper + UserHelperOffsets.ENABLED_FLAG):
            self.logger.info("Helper já estava ligado.")
            return True
        game_ui = self.read_game_field_ptr(GameOffsets.GAME_UI)
        location = self.memory.read_ptr(game_ui + GameUIOffsets.LOCATION_FRAME) if game_ui else 0
        button = self.memory.read_ptr(location + MLocationFrameOffsets.HELPER_START_BUTTON) if location else 0
        if not button:
            self.logger.warning("HelperStartButton nulo; não dá para simular o clique do Helper.")
            return False
        self.logger.info("Simulando clique no HelperStartButton (Button.Press)...")
        self.human.sleep_reaction()  # reação antes do clique
        self.press_button(button, "HelperStartButton")
        self.human.sleep_floor(0.3)  # deixa o jogo processar o clique
        enabled = bool(helper and self.memory.read_bool(helper + UserHelperOffsets.ENABLED_FLAG))
        if enabled:
            self.logger.info("Helper ligado (clique aceito — não é safezone).")
        else:
            self.logger.info(
                "Helper NÃO ligou (clique recusado — provável safezone, ou personagem ainda carregando)."
            )
        return enabled

    def send_chat_via_memory(self, text: str) -> bool:
        """Envia um comando no chat in-game por memória (sem teclado/foco).

        Escreve `text` no InputField (ChatFrame.m_InputField) e INVOCA o m_OnClick do
        botão Enviar (m_Submit) DIRETO via UnityEvent.Invoke. Validado ao vivo: limpa
        o m_Text e o /offattack faz o cliente voltar à tela de contas (off-attack).

        Por que não `Button.Press` nem `SendOnSubmit/SendOnEndEdit`:
        - `Button.Press()` aborta cedo em `!IsActive()/!IsInteractable()` (o m_Submit
          fica desabilitado com o chat recolhido) — nada acontece.
        - O ChatFrame NÃO escuta `InputField.onSubmit/onEndEdit` (provavelmente lê o
          Return no `Update()`), então disparar esses eventos não envia (m_Text não
          limpa). Quem envia de verdade é o handler do m_OnClick do m_Submit.
        Pré: estar no jogo (read_game_ui_status().core_ready)."""
        game_ui = self.read_game_field_ptr(GameOffsets.GAME_UI)
        if not game_ui:
            self.logger.warning("GameUI nulo; não dá para enviar chat por memória.")
            return False
        chat_frame = self.memory.read_ptr(game_ui + GameUIOffsets.CHAT_FRAME)
        if not chat_frame:
            self.logger.warning("ChatFrame nulo; não dá para enviar chat por memória.")
            return False
        input_field = self.memory.read_ptr(chat_frame + ChatFrameOffsets.INPUT_FIELD)
        submit = self.memory.read_ptr(chat_frame + ChatFrameOffsets.SUBMIT_BUTTON)
        on_click = self.memory.read_ptr(submit + UnityButtonOffsets.ON_CLICK) if submit else 0
        if not input_field or not on_click:
            self.logger.warning(
                "ChatFrame sem InputField/Submit.onClick (input=0x%X submit=0x%X onClick=0x%X).",
                input_field or 0, submit or 0, on_click or 0,
            )
            return False
        self.logger.info("Enviando chat por memória: %r", text)
        self.human.sleep_reaction()  # reação antes de escrever no chat
        try:
            self.set_input_text(input_field, text)  # verifica + re-tenta (anti-lixo do GC)
        except MemoryReadError as exc:
            # Não confirmou o texto no InputField -> NÃO envia (evita mandar lixo, ex.:
            # uma string de shader recolhida pelo GC). Melhor pular do que floodar errado.
            self.logger.warning("Chat NÃO enviado (%r não confirmou no campo): %s", text, exc)
            return False
        self.human.sleep(float(self.config.get("automation.chat_send_delay_seconds", 0.12) or 0.12))
        # ENVIA: invoca o m_OnClick do m_Submit (bypassa o gate do Button.Press).
        try:
            self.memory.main_thread_call(
                self.method_address("UnityEngine.Events.UnityEvent.Invoke"), on_click,
                label="chat m_Submit.onClick",
            )
        except MemoryReadError as exc:
            self.logger.warning("Falha ao invocar m_Submit.onClick do chat: %s", exc)
            return False
        return True

    # ── mapa atual (WorldIndex) + troca de mapa por memória ─────────────────────
    def read_current_map(self) -> int | None:
        """Numero do MAPA atual (Mega.SceneHandler.WorldIndex). Cruza com MAP_NAMES.
        None se nao der para ler (fora do mundo / cena nao pronta)."""
        try:
            scene = self.read_game_field_ptr(GameOffsets.SCENE_HANDLER)
            if not scene:
                return None
            return self.memory.read_int32(scene + SceneHandlerOffsets.WORLD_INDEX)
        except MemoryReadError:
            return None

    def wait_world_ready(self, timeout: float, target_map: int | None = None) -> bool:
        """Espera o mundo terminar de carregar (SceneHandler.IsWorldReady) apos um
        /move. Se `target_map` vier, exige tambem WorldIndex == target_map. True se
        confirmou dentro do tempo."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                scene = self.read_game_field_ptr(GameOffsets.SCENE_HANDLER)
                if scene:
                    ready = self.memory.read_bool(scene + SceneHandlerOffsets.IS_WORLD_READY)
                    loading = self.memory.read_bool(scene + SceneHandlerOffsets.IS_LOADING_WORLD)
                    world = self.memory.read_int32(scene + SceneHandlerOffsets.WORLD_INDEX)
                    if ready and not loading and (target_map is None or world == target_map):
                        return True
            except MemoryReadError:
                pass
            time.sleep(0.25)
        return False

    def move_to_map(self, token: str) -> None:
        """Troca de MAPA/variação pela memória enviando "/move <token>" (ex.: elbeland3).

        Caminho PADRÃO: envia como COMANDO DE CHAT (mesma via comprovada do /offattack,
        `send_chat_via_memory`) — NÃO depende de um RVA dedicado. O `/move` é um comando de
        servidor (igual ao /offattack); digitá-lo no chat teleporta. Fast-path OPCIONAL: se
        `CommandManager.MoveCmd` estiver fixado em method_rvas, chama o handler direto
        (string em rcx) — só uso se alguém descobrir/validar esse RVA (run_agent.py cmdmove).
        Levanta MemoryReadError se nenhum caminho funcionar. O servidor leva o char ao
        destino; depois o auto-move anda até a coordenada (ETAPA 2 do parking)."""
        token = str(token or "").strip()
        if not token:
            raise MemoryReadError("token de /move vazio")
        message_text = "/move " + token
        # Fast-path: handler direto do CommandManager, só se o RVA estiver fixado.
        try:
            fn = self.method_address("CommandManager.MoveCmd")
        except MemoryReadError:
            fn = 0
        if fn:
            message = self.il2cpp_string_new(message_text)
            # Metodo estatico bool(string): a mensagem vai em rcx. Risco de GC entre a
            # criacao da string e a chamada e mitigado pelo retry do chamador (_do_parking).
            self.memory.main_thread_call(fn, message, label="cmd /move")
            return
        # Padrão: enviar pelo chat (sem depender de RVA dedicado).
        if not self.send_chat_via_memory(message_text):
            raise MemoryReadError(
                f"falha ao enviar {message_text!r} pelo chat (e CommandManager.MoveCmd não fixado)"
            )

    # ── movimento por memória: andar até uma Coord (parking em safezone) ────────
    # Tudo aqui usa o MESMO caminho do clique no chão (o jogo manda o pacote de
    # andar ao servidor; o char anda tile a tile). NUNCA escrevemos a posição (o
    # servidor é autoritativo; teleporte por escrita = rubber-band/detecção).

    def read_player_body(self) -> int:
        """Mega.Game._Player (LocalCharacterBody*). 0 se ainda não entrou no mundo."""
        return self.read_game_field_ptr(GameOffsets.PLAYER)

    # Offsets candidatos da posição (em ordem de preferência). Coordinates (0x68) é
    # a posição ATUAL de tile; LastServerCoordinates (0x4E0) pode ficar (0,0) até o
    # servidor mandar a 1a posição; TargetCoordinates (0x70) é o destino do andar.
    _POSITION_CANDIDATES = (
        ("Coordinates", BodyOffsets.COORDINATES),
        ("LastServerCoordinates", LocalCharacterBodyOffsets.LAST_SERVER_COORD),
        ("TargetCoordinates", BodyOffsets.TARGET_COORDINATES),
    )

    def _read_coord_at(self, player: int, offset: int) -> tuple[int, int] | None:
        """Lê um Coord* em player+offset e devolve (x, y); None se nulo/ilegível."""
        try:
            coord = self.memory.read_ptr(player + offset)
            if not coord:
                return None
            x = self.memory.read_int32(coord + CoordOffsets.X)
            y = self.memory.read_int32(coord + CoordOffsets.Y)
        except MemoryReadError:
            return None
        return (x, y)

    def read_position_candidates(self, player: int | None = None) -> dict[str, tuple[int, int] | None]:
        """Diagnóstico: lê TODOS os candidatos de posição (para descobrir o offset
        certo quando algum vier (0,0))."""
        if player is None:
            player = self.read_player_body()
        if not player:
            return {}
        return {name: self._read_coord_at(player, off) for name, off in self._POSITION_CANDIDATES}

    def read_inventory(self) -> int:
        """Mega.LocalCharacterBody.Inventory (UserInventory*). 0 se ainda não populou
        (servidor manda os dados do inventário depois da entrada no mundo)."""
        player = self.read_player_body()
        if not player:
            return 0
        return self.memory.read_ptr(player + LocalCharacterBodyOffsets.INVENTORY)

    def read_zen(self) -> int | None:
        """ZEN ("dinheiro") do personagem (UserInventory + UserInventoryOffsets.ZEN, uint).
        None se o inventário ainda não populou (sem falso alarme)."""
        inv = self.read_inventory()
        if not inv:
            return None
        try:
            return int(self.memory.read_uint32(inv + UserInventoryOffsets.ZEN))
        except MemoryReadError:
            return None

    def read_zen_candidates(self) -> dict[str, int | None]:
        """Diagnóstico/calibração: lê TODOS os candidatos de moeda do UserInventory (p/
        descobrir qual offset é o ZEN comparando com o valor da tela). Espelha
        read_position_candidates. Vazio se o inventário não populou."""
        inv = self.read_inventory()
        if not inv:
            return {}
        out: dict[str, int | None] = {}
        for name, off in UserInventoryOffsets.ZEN_CANDIDATES.items():
            try:
                out[name] = int(self.memory.read_uint32(inv + off))
            except MemoryReadError:
                out[name] = None
        return out

    def read_player_position(self) -> tuple[int, int] | None:
        """Lê a posição do personagem como (x, y) de tile. None se indisponível.

        Tenta os candidatos em ordem (Coordinates -> LastServerCoordinates ->
        TargetCoordinates) e devolve o primeiro que não seja nulo nem (0,0). Se
        todos derem (0,0)/nulo, devolve None (em vez de mascarar com (0,0))."""
        player = self.read_player_body()
        if not player:
            return None
        first_seen: tuple[int, int] | None = None
        for _name, off in self._POSITION_CANDIDATES:
            pos = self._read_coord_at(player, off)
            if pos is None:
                continue
            if first_seen is None:
                first_seen = pos
            if pos != (0, 0):
                return pos
        return None

    # Candidatos ESTRITOS para CONFIRMAR chegada: só a posição ATUAL. NUNCA
    # TargetCoordinates(0x70) — esse é o DESTINO do andar e leria como "chegou" mesmo
    # com o char ainda a caminho/parado no meio (falseava o /offattack no lugar errado).
    _STRICT_POSITION_CANDIDATES = (
        ("Coordinates", BodyOffsets.COORDINATES),
        ("LastServerCoordinates", LocalCharacterBodyOffsets.LAST_SERVER_COORD),
    )

    def read_player_position_strict(self) -> tuple[int, int] | None:
        """Posição ATUAL (x,y) para CONFIRMAR chegada — só Coordinates/LastServer, sem
        TargetCoordinates. None se ambas derem (0,0)/nulo."""
        player = self.read_player_body()
        if not player:
            return None
        for _name, off in self._STRICT_POSITION_CANDIDATES:
            pos = self._read_coord_at(player, off)
            if pos and pos != (0, 0):
                return pos
        return None

    def read_move_state(self, player: int | None = None) -> dict:
        """Diagnóstico do movimento: estado interno que revela se uma chamada de move
        teve efeito (mesmo sem o char andar visivelmente). Ex.: se `target` mudar para
        a Coord pedida ou `auto_move_working` virar True, a chamada foi aceita."""
        if player is None:
            player = self.read_player_body()
        if not player:
            return {}

        def _flag(off: int) -> bool | None:
            try:
                return bool(self.memory.read_bool(player + off))
            except MemoryReadError:
                return None

        return {
            "pos": self.read_position_candidates(player),
            "target": self._read_coord_at(player, BodyOffsets.TARGET_COORDINATES),
            "auto_move_working": _flag(LocalCharacterBodyOffsets.AUTO_MOVE_WORKING),
            "is_following": _flag(LocalCharacterBodyOffsets.IS_FOLLOWING),
        }

    def _il2cpp_object_new_fn(self) -> int:
        """Resolve (e cacheia) o export il2cpp_object_new do GameAssembly.dll."""
        fn = self._il2cpp_exports.get("il2cpp_object_new")
        if fn is None:
            fn = self.memory.resolve_export(self.gameassembly_base, "il2cpp_object_new")
            self._il2cpp_exports["il2cpp_object_new"] = fn
        return fn

    def _coord_klass(self, player: int) -> int:
        """Deriva o Il2CppClass* de Mega.Coord do header de um Coord JÁ EXISTENTE no
        player (Il2CppObject.klass em +0x0). Evita depender de um RVA de TypeInfo só
        para Coord — o klass sai de um objeto vivo, que é robusto entre builds."""
        for off in (LocalCharacterBodyOffsets.LAST_SERVER_COORD,
                    BodyOffsets.TARGET_COORDINATES):
            coord = self.memory.read_ptr(player + off)
            if coord:
                klass = self.memory.read_ptr(coord)  # Il2CppObject.klass @ +0x0
                if klass:
                    return klass
        raise MemoryReadError(
            "Nenhum Coord vivo no player para derivar Mega.Coord (entre no mundo antes)"
        )

    def create_coord(self, x: int, y: int, player: int | None = None, attempts: int = 3) -> int:
        """Cria um Mega.Coord(x, y) gerenciado e retorna o ponteiro.

        Aloca via il2cpp_object_new (klass derivado de um Coord vivo) e chama
        Coord..ctor(this, x, y) na main thread (rcx=obj, rdx=x, r8=y). VERIFICA X/Y e
        re-tenta: o objeto recém-criado não está rooted entre o object_new e o uso, e
        o GC pode coletá-lo (mesma causa do lixo no chat) -> o move iria pra coord
        errada/garbage. Conferir evita isso."""
        if player is None:
            player = self.read_player_body()
        if not player:
            raise MemoryReadError("Player nulo; entre no mundo antes de criar Coord")
        klass = self._coord_klass(player)
        ctor = self.method_address("Mega.Coord..ctor")
        for i in range(max(1, attempts)):
            obj = self.memory.il2cpp_object_new(self._il2cpp_object_new_fn(), klass)
            if not obj:
                raise MemoryReadError("il2cpp_object_new(Coord) retornou nulo")
            # int32 em registrador: mascara p/ caber sem sinal (o callee lê EDX/R8D).
            self.memory.main_thread_call(
                ctor, obj, x & 0xFFFFFFFF, y & 0xFFFFFFFF, label="Coord..ctor"
            )
            try:
                gx = self.memory.read_int32(obj + CoordOffsets.X)
                gy = self.memory.read_int32(obj + CoordOffsets.Y)
            except MemoryReadError:
                gx = gy = None
            if (gx, gy) == (x, y):
                return obj
            self.logger.warning(
                "Coord..ctor divergiu (esperado=(%d,%d) lido=(%s,%s)) — re-tentando %d/%d (GC?).",
                x, y, gx, gy, i + 1, attempts,
            )
        raise MemoryReadError(f"Coord não confirmou (X,Y)=({x},{y}) após {attempts} tentativas")

    def move_player_to(
        self,
        x: int,
        y: int,
        method: str = "Move.AutoMoveToCoord",
        player: int | None = None,
        auto_type: int = 0,
        auto_helper: bool = False,
    ) -> None:
        """AUTO-MOVE até a coordenada (x, y), na main thread.

        Build 2026-06-21: o auto-move é `LocalCharacterBody.FBEGPANMKBC(Coord destination,
        int type, bool helper)` (achado por escrever AutoMoveWorking@0x498/Type@0x49C/
        Helper@0x4A0). Ele LIGA o auto-move e o jogo dirige o char CONTÍNUO até a Coord
        (sem re-emitir). Chamada NO PLAYER: rcx=player, rdx=Coord*, r8=int type, r9=bool
        helper — tudo registrador inteiro, SEM XMM/stack. `type`/`helper` ajustáveis se o
        auto-move precisar de outros valores (varrer pela probe)."""
        if player is None:
            player = self.read_player_body()
        if not player:
            raise MemoryReadError("Player nulo; entre no mundo antes de mover")
        coord = self.create_coord(x, y, player)
        fn = self.method_address(method)
        self.logger.info(
            "Auto-move -> (%d, %d) via %s (player=0x%X coord=0x%X type=%d helper=%s)",
            x, y, method, player, coord, int(auto_type), bool(auto_helper),
        )
        self.memory.main_thread_call(
            fn, player, coord, int(auto_type) & 0xFFFFFFFF, 1 if auto_helper else 0,
            label=f"move {method}",
        )

    def wait_until_near(
        self, x: int, y: int, distance: int = 1, timeout_s: float = 20.0
    ) -> bool:
        """Faz poll da posição até chegar a `distance` tiles de (x, y) ou estourar
        o tempo. Retorna True se chegou. Best-effort (não lança)."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            pos = self.read_player_position()
            if pos and abs(pos[0] - x) <= distance and abs(pos[1] - y) <= distance:
                return True
            time.sleep(0.3)
        return False

    def wait_until_arrived(
        self, x: int, y: int, distance: int = 1, timeout_s: float = 90.0,
        no_progress_s: float = 5.0,
    ) -> bool:
        """Espera o char CHEGAR a `distance` tiles de (x, y). Diferente de
        `wait_until_near`, tolera caminhadas LONGAS (teto generoso) mas DESISTE cedo se a
        posição parar de mudar por `no_progress_s` (travou / não está andando). Retorna
        True se chegou. Best-effort (não lança)."""
        deadline = time.monotonic() + timeout_s
        last_pos: tuple[int, int] | None = None
        last_change = time.monotonic()
        while time.monotonic() < deadline:
            pos = self.read_player_position()
            if pos and abs(pos[0] - x) <= distance and abs(pos[1] - y) <= distance:
                return True
            now = time.monotonic()
            if pos is not None and pos != last_pos:
                last_pos = pos
                last_change = now
            elif now - last_change >= no_progress_s:
                self.logger.info(
                    "wait_until_arrived: posição parou (%s) há %.1fs — desistindo.", pos, no_progress_s
                )
                return False
            time.sleep(0.3)
        return False

    # ── follow SIMULADO (R&D) — seguir um Body por escrita de memória ───────────
    # Sem main_thread_call: escreve LocalCharacterBody.FollowBody + IsFollowing e o
    # jogo pathfinda continuamente até o Body. Achar o Body alvo pelo nome no
    # BodyManager. (Para coordenada vazia o passo seguinte é forjar o alvo — ver plano.)

    def read_body_manager(self) -> int:
        return self.read_game_field_ptr(GameOffsets.BODY_MANAGER)

    def iter_world_bodies(self, limit: int = 512) -> list[int]:
        """Lê os Body* AO VIVO na view via Viewport.ObjectList (Dictionary<int,
        ViewportObject>). Cada value é um ViewportObject*; se for um ViewportBody, o Body
        está em +0x18 (ViewportItem tem outra coisa lá — o nome inválido é filtrado depois).

        NÃO usa BodyManager.CacheData: aquele é um cache de 60s dos bodies que SAÍRAM da
        view e fica vazio com tudo na tela. O dump (2026-06-04) confirma Game.Viewport@0x120
        -> ObjectList@0x20 (keyado pelo servercode)."""
        game = self.read_game_instance()
        viewport = self.memory.read_ptr(game + GameOffsets.VIEWPORT) if game else 0
        objlist = self.memory.read_ptr(viewport + ViewportOffsets.OBJECT_LIST) if viewport else 0
        if not objlist:
            return []
        entries = self.memory.read_ptr(objlist + Il2CppDictOffsets.ENTRIES)
        try:
            count = self.memory.read_int32(objlist + Il2CppDictOffsets.COUNT)
        except MemoryReadError:
            count = 0
        if not entries or count <= 0 or count > limit:
            self.logger.debug(
                "iter_world_bodies: viewport=0x%X objlist=0x%X entries=0x%X count=%s (view vazia/inesperado)",
                viewport, objlist, entries, count,
            )
            return []
        # Entry<int, ViewportObject(ref)>: hashCode(0),next(4),key(8),value.ptr(0x10). size=0x18.
        # hashCode < 0 => slot livre (pular). value = ViewportObject*; Body em +0x18.
        entry_size = 0x18
        value_off = 0x10
        body_off = ViewportBodyOffsets.BODY
        base = entries + Il2CppOffsets.ARRAY_FIRST_ELEMENT
        bodies: list[int] = []
        for i in range(count):
            e = base + i * entry_size
            try:
                if self.memory.read_int32(e) < 0:  # slot livre/removido
                    continue
                vo = self.memory.read_ptr(e + value_off)
                if not vo:
                    continue
                body = self.memory.read_ptr(vo + body_off)
            except MemoryReadError:
                continue
            if body:
                bodies.append(body)
        return bodies

    def read_body_name(self, body: int) -> str:
        if not body:
            return ""
        ptr = self.memory.read_ptr(body + BodyOffsets.NAME)
        return self.memory.read_il2cpp_string(ptr, 64) if ptr else ""

    def world_body_names(self) -> list[str]:
        """Censo dos nomes de TODOS os bodies carregados no mundo (viewport). Vazio se a
        BodyManager.CacheData estiver vazia (cliente ainda não recebeu vizinhos, ou nenhum
        por perto). Usado p/ diagnosticar/decidir o DAR PT (precisa do alvo carregado)."""
        names: list[str] = []
        for body in self.iter_world_bodies():
            try:
                nm = self.read_body_name(body)
            except MemoryReadError:
                continue
            # Filtra ruído: a ObjectList mistura bodies e ITENS; um item lido como Body dá
            # nome inválido. Mantém só nomes plausíveis (curtos e imprimíveis).
            if nm and nm.isprintable() and len(nm) <= 24:
                names.append(nm)
        return names

    def find_body_by_name(self, name: str) -> int:
        """Procura um Body* no mundo pelo nome (case-insensitive). 0 se não achar."""
        target = str(name or "").strip().lower()
        if not target:
            return 0
        found = []
        for body in self.iter_world_bodies():
            try:
                nm = self.read_body_name(body)
            except MemoryReadError:
                continue
            if nm:
                found.append(nm)
                if nm.strip().lower() == target:
                    return body
        self.logger.info("find_body_by_name(%r): não achou. Bodies vistos: %s", name, found)
        return 0

    def follow_body(self, target_body: int) -> None:
        """Follow SIMULADO por ESCRITA: seta LocalCharacterBody.FollowBody=target e
        IsFollowing=1 (sem main_thread_call). O jogo pathfinda continuamente até ele."""
        player = self.read_player_body()
        if not player:
            raise MemoryReadError("Player nulo; entre no mundo antes de seguir")
        if not target_body:
            raise MemoryReadError("Body alvo nulo p/ follow")
        self.memory.write_ptr(player + LocalCharacterBodyOffsets.FOLLOW_BODY, target_body)
        self.memory.write_bool(player + LocalCharacterBodyOffsets.IS_FOLLOWING, True)
        self.logger.info(
            "Follow simulado: FollowBody=0x%X IsFollowing=1 (player=0x%X)", target_body, player
        )

    def stop_follow(self) -> None:
        player = self.read_player_body()
        if player:
            self.memory.write_bool(player + LocalCharacterBodyOffsets.IS_FOLLOWING, False)

    # ── PARTY (PT) — R&D: ler estado e testar convite por memória ────────────────
    def read_body_coord(self, body: int) -> tuple[int, int] | None:
        """(x, y) de tile de um Body qualquer (Body.COORDINATES 0x68 -> Coord X/Y). None
        se não der para ler. Usado p/ listar vizinhos com sua posição."""
        try:
            coord = self.memory.read_ptr(body + BodyOffsets.COORDINATES) if body else 0
            if not coord:
                return None
            return (self.memory.read_int32(coord + CoordOffsets.X),
                    self.memory.read_int32(coord + CoordOffsets.Y))
        except MemoryReadError:
            return None

    def read_party(self) -> dict:
        """Estado da party do PRÓPRIO personagem (Player + LocalCharacterBody.PARTY 0x1C8 ->
        UserParty). Retorna {in_party, is_leader, leader, members:[nomes], own_slot}.
        own_slot = MemberInfo.Slot (+0x10) do membro cujo Name == o nome do char (p/ sair da
        party). Best-effort: leituras inválidas viram {error:...}."""
        try:
            player = self.read_player_body()
            if not player:
                return {"in_party": False, "members": [], "own_slot": None, "error": "player nulo (fora do mundo?)"}
            own_name = (self.read_body_name(player) or "").strip().lower()
            up = self.memory.read_ptr(player + LocalCharacterBodyOffsets.PARTY)
            if not up:
                return {"in_party": False, "members": [], "own_slot": None}
            in_party = bool(self.memory.read_bool(up + UserPartyOffsets.IN_PARTY))
            is_leader = bool(self.memory.read_bool(up + UserPartyOffsets.IS_LEADER))
            leader_ptr = self.memory.read_ptr(up + UserPartyOffsets.LEADER)
            leader = self.memory.read_il2cpp_string(leader_ptr, 64) if leader_ptr else ""
            members: list[str] = []
            own_slot: int | None = None
            mlist = self.memory.read_ptr(up + UserPartyOffsets.MEMBERS)
            if mlist:
                for m in self.memory.read_list_elements(mlist, limit=8):
                    if not m:
                        continue
                    np = self.memory.read_ptr(m + PartyMemberInfoOffsets.NAME)
                    nm = self.memory.read_il2cpp_string(np, 64) if np else ""
                    if nm:
                        members.append(nm)
                        if own_name and nm.strip().lower() == own_name:
                            own_slot = self.memory.read_int32(m + PartyMemberInfoOffsets.SLOT)
            return {"in_party": in_party, "is_leader": is_leader, "leader": leader,
                    "members": members, "own_slot": own_slot}
        except MemoryReadError as exc:
            return {"in_party": False, "members": [], "own_slot": None, "error": str(exc)}

    # ── DAR PT: pedir party por PACOTE de rede (off-thread, sem hijack) ──────────
    def _byte_array_class(self) -> int:
        """Klass IL2CPP de `byte[]` (cacheado). São lookups de METADADO (sem alocar/GC), logo
        seguros OFF-THREAD: il2cpp_get_corlib -> il2cpp_class_from_name(corlib,"System","Byte")
        -> il2cpp_array_class_get(byteClass, 1). Usado p/ montar o byte[] FALSO do pacote."""
        if self._byte_array_klass:
            return self._byte_array_klass
        corlib = self.memory.off_thread_call(self._il2cpp_export("il2cpp_get_corlib"),
                                             label="il2cpp_get_corlib")
        if not corlib:
            raise MemoryReadError("il2cpp_get_corlib retornou 0")
        ns = self.memory.alloc_remote(b"System\x00")
        nm = self.memory.alloc_remote(b"Byte\x00")
        byte_class = self.memory.off_thread_call(self._il2cpp_export("il2cpp_class_from_name"),
                                                corlib, ns, nm, label="il2cpp_class_from_name(System.Byte)")
        if not byte_class:
            raise MemoryReadError("il2cpp_class_from_name(System.Byte) retornou 0")
        arr_class = self.memory.off_thread_call(self._il2cpp_export("il2cpp_array_class_get"),
                                               byte_class, 1, label="il2cpp_array_class_get(byte,1)")
        if not arr_class:
            raise MemoryReadError("il2cpp_array_class_get(byte[]) retornou 0")
        self._byte_array_klass = arr_class
        self.logger.info("Party: klass de byte[] resolvido (corlib=0x%X byte=0x%X byte[]=0x%X).",
                         corlib, byte_class, arr_class)
        return arr_class

    def _send_game_packet(self, pkt: bytes) -> None:
        """Envia um pacote CRU ao game server chamando GSConnection.BFPIIGGMIGN NA MAIN THREAD.

        Monta um `byte[]` FALSO: buffer cru com cabeçalho IL2CPP — [klass @0x0][monitor @0x8]
        [bounds @0x10=0][max_length @0x18][data @0x20...] — evitando alocar via il2cpp_array_new.
        Depois chama GSConnection.BFPIIGGMIGN(conn, arr, false, false). conn = Game._GameServer.

        Por que MAIN THREAD e não off-thread: BFPIIGGMIGN é um método GERENCIADO (mexe em
        GC/estado por-thread do il2cpp). Rodá-lo numa CreateRemoteThread NÃO anexada ao
        runtime CRASHA o cliente (visto ao vivo 30/06: o send 'voltava' e ~1s depois o
        processo morria com ReadProcessMemory 299). A main thread já está anexada ao il2cpp e
        é o caminho estável (mesmo do /offattack, login etc.). BFPIIGGMIGN não toca Unity
        (só rede), então é seguro no hijack. Os lookups de METADADO (il2cpp_get_corlib/
        class_from_name/array_class_get) seguem off-thread (são exports C puros, sem GC)."""
        klass = self._byte_array_class()
        conn = self.read_game_field_ptr(GameOffsets.GAME_GAMESERVER)
        if not conn:
            raise MemoryReadError("GSConnection nulo (Game._GameServer) — sem conexão p/ enviar")
        n = len(pkt)
        arr = self.memory.alloc_remote(b"\x00" * (0x20 + n))
        self.memory.write_ptr(arr + 0x00, klass)       # klass do byte[]
        self.memory.write_ptr(arr + 0x10, 0)           # bounds = null (SZArray 1D)
        self.memory.write_ptr(arr + 0x18, n)           # max_length
        self.memory.write_bytes(arr + 0x20, pkt)       # data
        fn = self.method_address("GSConnection.BFPIIGGMIGN")
        self.logger.info("Party/packet: BFPIIGGMIGN(conn=0x%X arr=0x%X[%d]) pkt=%s", conn, arr, n, pkt.hex())
        self.memory.main_thread_call(fn, conn, arr, 0, 0, label="GSConnection.BFPIIGGMIGN(party)")
        # arr e as strings vazam de propósito (curtos; o send já leu sincronamente).

    def request_party_by_nick(self, nicks: list[str]) -> tuple[bool, str | None]:
        """DÁ PT: pede party ao 1º nick da lista que estiver POR PERTO (no mundo/viewport).

        Acha o Body pelo nome (find_body_by_name), lê o servercode (Body.Index +0x20) e envia
        o pacote {0x3A, 0x05, 0x8B, SC_HI, SC_LO} (opcode 0x8B = request party). Retorna
        (enviado, nick). Não confunde com aceitar: a entrada do alvo na PT é o servidor que
        faz (com a mesma /re auto, entra sozinho)."""
        for nick in nicks or []:
            nick = str(nick or "").strip()
            if not nick:
                continue
            body = self.find_body_by_name(nick)
            if not body:
                continue
            sc = int(self.memory.read_int32(body + BodyOffsets.INDEX)) & 0xFFFF
            pkt = bytes([0x3A, 0x05, 0x8B, (sc >> 8) & 0xFF, sc & 0xFF])
            self.logger.info("Pedir PT: nick=%r body=0x%X servercode=%d.", nick, body, sc)
            self._send_game_packet(pkt)
            return True, nick
        self.logger.info("Pedir PT: nenhum dos nicks %s está por perto.", list(nicks or []))
        return False, None

    def leave_party(self) -> bool:
        """Sai da party atual: UserParty.LHPGHADHCDO(int slot) por off_thread_call. slot = o
        próprio slot (read_party.own_slot). False se não está em party / sem slot."""
        info = self.read_party()
        if not info.get("in_party"):
            return False
        slot = info.get("own_slot")
        if slot is None:
            self.logger.info("leave_party: em party mas não achei meu slot (membros=%s).", info.get("members"))
            return False
        fn = self.method_address("UserParty.LHPGHADHCDO")
        self.logger.info("Sair da PT: LHPGHADHCDO(slot=%d).", slot)
        self.memory.off_thread_call(fn, int(slot), label="UserParty.LHPGHADHCDO(leave)")
        return True

    def ensure_run_in_background(self) -> None:
        """Força UnityEngine.Application.runInBackground = true por memória.

        Sem isso, se runInBackground=false e o MEGAMU perder o foco (usuário em outro
        jogo), o Unity pausa o loop principal e o acionamento por memória
        (main_thread_call) deixa de capturar a thread. Best-effort: loga e segue."""
        try:
            fn = self.method_address("UnityEngine.Application.set_runInBackground")
        except MemoryReadError:
            return  # RVA não configurado neste build; segue sem forçar
        try:
            # Método estático: rcx = valor (true). main_thread_call exige rcx != 0,
            # e queremos exatamente true, então 1 serve.
            self.memory.main_thread_call(fn, 1, label="set_runInBackground")
            self.logger.info("Application.runInBackground = true (segundo plano garantido).")
        except MemoryReadError as exc:
            self.logger.info("Não consegui forçar runInBackground: %s", exc)

    def ensure_frame_rate_cap(self) -> None:
        """Capa o FPS do cliente (Application.targetFrameRate) no modo memória.

        Com muitos clientes o GPU satura e o present/swap de um cliente em 2º plano
        BLOQUEIA (main thread presa em ntdll) -> o loop congela e o main_thread_call não
        captura a thread em GameAssembly (era a causa da seleção de servidor estourar com
        a máquina cheia). Capar o FPS reduz a carga de GPU e mantém o loop vivo. Lê
        `automation.memory_ui_target_fps` (0/negativo = não mexe). Setado no carregamento
        (onde o main_thread_call funciona) e persiste pela sessão. Best-effort."""
        try:
            fps = int(self.config.get("automation.memory_ui_target_fps", 60) or 0)
        except (TypeError, ValueError):
            fps = 0
        if fps <= 0:
            return  # sem limite (comportamento antigo)
        try:
            fn = self.method_address("UnityEngine.Application.set_targetFrameRate")
        except MemoryReadError:
            return  # RVA não configurado neste build; segue sem capar
        try:
            self.memory.main_thread_call(fn, fps, label="set_targetFrameRate")  # estático: rcx = valor
            self.logger.info("Application.targetFrameRate = %d (FPS limitado p/ aliviar GPU).", fps)
        except MemoryReadError as exc:
            self.logger.info("Não consegui limitar o FPS: %s", exc)

    def invoke_account_list_another_onclick(self) -> bool:
        """Fallback experimental para invocar m_OnClick diretamente."""
        button = self.read_account_list_another_button()
        if not button:
            self.logger.warning("AccountListAnotherButton pointer is null")
            return False
        onclick = self.memory.read_ptr(button + UnityButtonOffsets.ON_CLICK)
        if not onclick:
            self.logger.warning("AccountListAnotherButton.m_OnClick pointer is null")
            return False
        function = self.method_address("UnityEngine.Events.UnityEvent.Invoke")
        self.logger.info(
            "Invoking AccountListAnotherButton.m_OnClick via UnityEvent.Invoke: event=0x%X func=0x%X",
            onclick,
            function,
        )
        self.memory.remote_call_void_this_method(function, onclick)
        return True

    def wait_for_mloginui(self, timeout: float) -> int:
        """Espera a tela de login existir antes de qualquer input."""
        start = time.monotonic()
        deadline = start + timeout
        last_error = None
        last_log = 0.0
        diagnosed = False
        while time.monotonic() < deadline:
            try:
                instance = self.read_mloginui_instance()
                if instance:
                    self.logger.info("MLoginUI.Instance=0x%X", instance)
                    return instance
            except MemoryReadError as exc:
                last_error = exc
            now = time.monotonic()
            if now - last_log >= 5:
                self.logger.info("Waiting for MLoginUI.Instance...")
                last_log = now
                # So diagnostica se ja demorou demais (a tela de login pode levar
                # ~10s para ser criada; antes disso o erro de leitura e esperado).
                if not diagnosed and now - start >= 30:
                    self.diagnose_il2cpp_lookup()
                    diagnosed = True
            time.sleep(self.poll_interval)
        raise TimeoutError(f"Timed out waiting for MLoginUI.Instance ({last_error})")

    def diagnose_il2cpp_lookup(self) -> None:
        """Loga cada passo da resolucao IL2CPP para revelar offsets desatualizados.

        Se o TypeInfo* ou a Instance vierem 0 (ou valores absurdos), os RVAs em
        memory.type_info_rvas nao batem com este build do GameAssembly.dll.
        """
        base = self.gameassembly_base
        rvas = self.config.get("memory.type_info_rvas", {}) or {}
        self.logger.info("Diagnostico IL2CPP: GameAssembly base=0x%X", base)
        for name in ("Mega.MLoginUI", "Mega.Game"):
            rva = int(rvas.get(name, 0) or 0)
            if not rva:
                self.logger.info("  %s: RVA ausente em memory.type_info_rvas", name)
                continue
            addr = base + rva
            try:
                klass = self.memory.read_ptr(addr)
            except Exception as exc:
                self.logger.info("  %s: erro lendo TypeInfo* @0x%X (RVA 0x%X): %s", name, addr, rva, exc)
                continue
            self.logger.info("  %s: TypeInfo* @0x%X (RVA 0x%X) -> 0x%X", name, addr, rva, klass)
            if not klass:
                continue
            try:
                static_fields = self.memory.read_ptr(klass + Il2CppOffsets.CLASS_STATIC_FIELDS)
                instance = (
                    self.memory.read_ptr(static_fields + Il2CppOffsets.STATIC_INSTANCE)
                    if static_fields else 0
                )
                self.logger.info("    static_fields=0x%X instance=0x%X", static_fields, instance)
            except Exception as exc:
                self.logger.info("    erro lendo static_fields/instance: %s", exc)
        self.logger.warning(
            "Se TypeInfo*/instance vierem 0 ou absurdos, os offsets nao batem com este build. "
            "Atualize memory.type_info_rvas (e os offsets de campo) com um dump novo do GameAssembly.dll atual. "
            "Veja docs/implementation-guide.md."
        )

    def wait_for_state(
        self,
        predicate: Callable[[LoginStateSnapshot], bool],
        timeout: float,
        label: str,
    ) -> LoginStateSnapshot:
        """Aguarda ate o predicate aceitar o snapshot atual do LoginUI."""
        deadline = time.monotonic() + timeout
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                snapshot = self.read_login_state()
                # Estado logado e atributo da instancia: chamadas encadeadas de
                # wait_for_state nao repetem a linha do mesmo estado no log.
                if snapshot.state != self._last_logged_state:
                    self.logger.info(
                        "Login state: %s (%s), state_time=%.2f active_servers=%s",
                        snapshot.state.name,
                        snapshot.state.value,
                        snapshot.state_time,
                        snapshot.active_server_count,
                    )
                    self._last_logged_state = snapshot.state
                if predicate(snapshot):
                    return snapshot
            except Exception as exc:  # memory may be unavailable while Unity loads
                last_error = exc
                self.logger.debug("Waiting for %s: %s", label, exc)
            time.sleep(self.poll_interval)
        raise TimeoutError(f"Timed out waiting for {label}; last_error={last_error}")

    def read_servers(self) -> list[ServerInfo]:
        """Le ServerList.List e converte cada entrada em ServerInfo."""
        server_list = self.read_game_field_ptr(GameOffsets.SERVER_LIST)
        if not server_list:
            return []
        list_ptr = self.memory.read_ptr(server_list + ServerListOffsets.LIST)
        # A ServerList.List do jogo acumula entradas a cada retorno a tela de
        # servidores (hoje ja vimos 392+ numa sessao longa); as duplicatas velhas
        # vem com visible=False e sao filtradas adiante. Limite alto: o guard de
        # "Invalid List<T> size" fica so para corrupcao real de memoria.
        entries = self.memory.read_list_elements(list_ptr, limit=4096)
        servers: list[ServerInfo] = []
        for index, entry in enumerate(entries):
            if not entry:
                continue
            try:
                server = self.memory.read_ptr(entry + ServerEntryOffsets.BASE_SERVER)
                if not server:
                    continue
                strings = {
                    "string_20": self._safe_string(server + ServerBaseOffsets.STRING_20),
                    "string_28": self._safe_string(server + ServerBaseOffsets.STRING_28),
                    "string_30": self._safe_string(server + ServerBaseOffsets.STRING_30),
                    "string_38": self._safe_string(server + ServerBaseOffsets.STRING_38),
                    "string_40": self._safe_string(server + ServerBaseOffsets.STRING_40),
                }
                ints = {
                    "int_18": self.memory.read_int32(server + ServerBaseOffsets.INT_18),
                    "int_1c": self.memory.read_int32(server + ServerBaseOffsets.INT_1C),
                    "int_48": self.memory.read_int32(server + ServerBaseOffsets.INT_48),
                    "int_4c": self.memory.read_int32(server + ServerBaseOffsets.INT_4C),
                    "int_50": self.memory.read_int32(server + ServerBaseOffsets.INT_50),
                }
                servers.append(
                    ServerInfo(
                        index=index,
                        entry_address=entry,
                        server_address=server,
                        available_flag=self.memory.read_bool(entry + ServerEntryOffsets.FLAG_A),
                        locked_flag=self.memory.read_bool(entry + ServerEntryOffsets.FLAG_B),
                        wrapper_int=self.memory.read_int32(entry + ServerEntryOffsets.INT_A),
                        ints=ints,
                        strings=strings,
                    )
                )
            except MemoryReadError as exc:
                self.logger.debug("Skipping server entry %s: %s", index, exc)
        return servers

    def read_characters(self) -> list[CharacterInfo]:
        """Le UserAccount.Info.Characters depois que o lobby carregar."""
        user_account = self.read_game_field_ptr(GameOffsets.USER_ACCOUNT)
        if not user_account:
            return []
        account_info = self.memory.read_ptr(user_account + UserAccountOffsets.INFO)
        if not account_info:
            return []
        characters_list = self.memory.read_ptr(account_info + AccountInfoOffsets.CHARACTERS)
        characters = self.memory.read_list_elements(characters_list, limit=64)
        result: list[CharacterInfo] = []
        for index, character in enumerate(characters):
            if not character:
                continue
            try:
                result.append(
                    CharacterInfo(
                        index=index,
                        address=character,
                        account=self._safe_string(character + CharacterInfoOffsets.ACCOUNT),
                        slot=self.memory.read_int32(character + CharacterInfoOffsets.SLOT),
                        name=self._safe_string(character + CharacterInfoOffsets.NAME),
                        level=self.memory.read_int32(character + CharacterInfoOffsets.LEVEL),
                        ctl_code=self.memory.read_int32(character + CharacterInfoOffsets.CTL_CODE),
                        class_code=self.memory.read_int32(character + CharacterInfoOffsets.CLASS),
                        change_up=self.memory.read_int32(character + CharacterInfoOffsets.CHANGE_UP),
                        guild_status=self.memory.read_int32(
                            character + CharacterInfoOffsets.GUILD_STATUS
                        ),
                    )
                )
            except MemoryReadError as exc:
                self.logger.debug("Skipping character entry %s: %s", index, exc)
        return result

    def read_lobby_ui_status(self) -> LobbyUiStatus:
        """Le MLobbyUI para diagnosticar a tela de selecao de personagens."""
        lobby_ui = self.read_game_field_ptr(GameOffsets.LOBBY_UI)
        if not lobby_ui:
            return LobbyUiStatus(0, 0, 0, None, tuple())

        entry_button = self.memory.read_ptr(
            lobby_ui + LobbyUIOffsets.CHARACTER_ENTRY_BUTTON
        )
        character_ui_array = self.memory.read_ptr(
            lobby_ui + LobbyUIOffsets.CHARACTER_UI_ARRAY
        )
        selected_index: int | None
        try:
            selected_index = self.memory.read_int32(lobby_ui + LobbyUIOffsets.SELECTED_INDEX)
        except MemoryReadError:
            selected_index = None

        entries = tuple(self._read_lobby_character_ui_entries(character_ui_array))
        return LobbyUiStatus(
            lobby_ui=lobby_ui,
            character_entry_button=entry_button,
            character_ui_array=character_ui_array,
            selected_index=selected_index,
            character_ui_entries=entries,
        )

    def _read_lobby_character_ui_entries(
        self,
        array_address: int,
        limit: int = 64,
    ) -> list[LobbyCharacterUiEntry]:
        """Le array gerenciado MLobbyUI.IPKLGFPOKLH[] com tolerancia a nulos."""
        if not array_address:
            return []
        max_length = self.memory.read_int32(array_address + Il2CppOffsets.ARRAY_MAX_LENGTH)
        if max_length < 0 or max_length > limit:
            raise MemoryReadError(
                f"Invalid MLobbyUI character UI array length {max_length}"
            )
        entries: list[LobbyCharacterUiEntry] = []
        for index in range(max_length):
            wrapper = self.memory.read_ptr(
                array_address + Il2CppOffsets.ARRAY_FIRST_ELEMENT + index * 8
            )
            if not wrapper:
                continue
            try:
                entries.append(
                    LobbyCharacterUiEntry(
                        index=index,
                        wrapper_address=wrapper,
                        character_address=self.memory.read_ptr(
                            wrapper + LobbyCharacterUiOffsets.CHARACTER
                        ),
                        game_object=self.memory.read_ptr(
                            wrapper + LobbyCharacterUiOffsets.GAME_OBJECT
                        ),
                    )
                )
            except MemoryReadError as exc:
                self.logger.debug("Skipping lobby character UI entry %s: %s", index, exc)
        return entries

    def read_game_ui_status(self) -> GameUiStatus:
        """Valida GameUI, ChatFrame, LocationFrame, HelperWindow e chat habilitado."""
        game_ui = self.read_game_field_ptr(GameOffsets.GAME_UI)
        if not game_ui:
            return GameUiStatus(0, 0, 0, 0, False)
        chat_frame = self.memory.read_ptr(game_ui + GameUIOffsets.CHAT_FRAME)
        location_frame = self.memory.read_ptr(game_ui + GameUIOffsets.LOCATION_FRAME)
        helper_window = self.memory.read_ptr(game_ui + GameUIOffsets.HELPER_WINDOW)
        chat_enabled = False
        if chat_frame:
            try:
                chat_enabled = self.memory.read_bool(chat_frame + ChatFrameOffsets.ENABLED)
            except MemoryReadError:
                chat_enabled = False
        return GameUiStatus(game_ui, chat_frame, location_frame, helper_window, chat_enabled)

    def read_current_character(self) -> tuple[int, str | None]:
        """(ponteiro, nome) de UserAccount.CurrentCharacter. best-effort.

        Quando o personagem entra no mundo, o jogo popula CurrentCharacter e seus
        campos (incluindo o nome). ptr != 0 com nome legivel e um indicador forte
        de que os dados do personagem ja carregaram — usado para nao ligar o Helper
        (HOME) cedo demais (antes das skills, o que dispara "selecione uma skill").
        """
        try:
            user_account = self.read_game_field_ptr(GameOffsets.USER_ACCOUNT)
            if not user_account:
                return 0, None
            current = self.memory.read_ptr(user_account + UserAccountOffsets.CURRENT_CHARACTER)
            if not current:
                return 0, None
            name = self._safe_string(current + CharacterInfoOffsets.NAME)
            return current, name
        except MemoryReadError:
            return 0, None

    def wait_for_character_loaded(self, timeout: float) -> bool:
        """Espera CurrentCharacter aparecer com nome legivel (personagem no mundo).

        Best-effort e instrumentado: loga o sinal para confirmar/refinar em relogs
        reais. Retorna True se confirmou; False no timeout (o chamador entao segue
        apenas com o delay fixo). Se o caminho de offset estiver indisponivel neste
        build (user_account sempre 0), desiste cedo para nao penalizar o relog.
        """
        deadline = time.monotonic() + max(0.0, timeout)
        saw_user_account = False
        misses = 0
        while time.monotonic() < deadline:
            user_account = self.read_game_field_ptr(GameOffsets.USER_ACCOUNT)
            if user_account:
                saw_user_account = True
                current, name = self.read_current_character()
                if current and name:
                    self.logger.info(
                        "Personagem carregado (CurrentCharacter=0x%X name=%r); liberando Helper.",
                        current, name,
                    )
                    return True
            else:
                misses += 1
                if not saw_user_account and misses >= 5:
                    self.logger.info(
                        "wait_for_character_loaded: UserAccount indisponivel neste build; "
                        "seguindo so com o delay fixo."
                    )
                    return False
            time.sleep(self.poll_interval)
        self.logger.info(
            "wait_for_character_loaded: sinal nao confirmou em %.1fs; seguindo com o delay fixo.",
            timeout,
        )
        return False

    def read_skills_loaded(self) -> bool:
        """True quando as skills do personagem ja carregaram do servidor.

        Sinal principal: a skill principal do Helper resolveu
        (Game._Player.Helper.Option.MainSkill != 0) — é exatamente a condição do erro
        "you don't selected any skill" do Helper. Fallback (independente da config do
        Helper): a lista de skills do personagem (UserSkill.SKILL_LIST) ficou não-vazia
        OU a skill ativa (UserSkill._Active) está setada. Best-effort: qualquer leitura
        inválida vira False (o chamador segue com o delay fixo)."""
        try:
            game = self.read_game_instance()
            if not game:
                return False
            player = self.memory.read_ptr(game + GameOffsets.PLAYER)
            if not player:
                return False
            # 1) skill principal do Helper resolvida (casa com o erro do Helper).
            helper = self.memory.read_ptr(player + LocalCharacterBodyOffsets.HELPER)
            if helper:
                option = self.memory.read_ptr(helper + UserHelperOffsets.OPTION)
                if option and self.memory.read_ptr(option + HelperOptionOffsets.MAIN_SKILL):
                    return True
            # 2) fallback: a lista de skills do personagem carregou.
            skill = self.memory.read_ptr(player + LocalCharacterBodyOffsets.SKILL)
            if not skill:
                return False
            if self.memory.read_ptr(skill + UserSkillOffsets.ACTIVE):
                return True
            skill_list = self.memory.read_ptr(skill + UserSkillOffsets.SKILL_LIST)
            if skill_list:
                count = self.memory.read_int32(skill_list + Il2CppOffsets.ARRAY_MAX_LENGTH)
                if count and count > 0:
                    return True
            return False
        except MemoryReadError:
            return False

    def wait_for_skills_loaded(self, timeout: float) -> bool:
        """Espera as skills do personagem carregarem antes de ligar o Helper.

        Em servidores instáveis as skills demoram a chegar; ligar o Helper (HOME)
        antes dispara "you don't selected any skill" e quebra o fluxo. Best-effort e
        instrumentado: retorna True ao confirmar; False no timeout (o chamador segue
        com o delay fixo). Ver read_skills_loaded para o sinal."""
        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() < deadline:
            if self.read_skills_loaded():
                self.logger.info("Skills do personagem carregadas; liberando o Helper.")
                return True
            time.sleep(self.poll_interval)
        self.logger.info(
            "wait_for_skills_loaded: skills não confirmaram em %.1fs; seguindo com o delay fixo.",
            timeout,
        )
        return False

    def read_own_skills_loaded(self) -> bool:
        """True só quando as skills do PRÓPRIO personagem chegaram do servidor.

        Diferente de read_skills_loaded, IGNORA o sinal Helper.Option.MainSkill: essa é
        a skill SALVA/configurada do Helper e pode estar setada ANTES das skills reais
        chegarem (falso-positivo -> Helper liga cedo e o jogo aborta com "you don't
        selected any skill"). Aqui o gate é só o UserSkill do personagem: skill ativa
        (UserSkill._Active) setada OU a lista de skills (UserSkill.SKILL_LIST) não-vazia.
        Best-effort: qualquer leitura inválida vira False (o chamador decide)."""
        try:
            game = self.read_game_instance()
            if not game:
                return False
            player = self.memory.read_ptr(game + GameOffsets.PLAYER)
            if not player:
                return False
            skill = self.memory.read_ptr(player + LocalCharacterBodyOffsets.SKILL)
            if not skill:
                return False
            if self.memory.read_ptr(skill + UserSkillOffsets.ACTIVE):
                return True
            skill_list = self.memory.read_ptr(skill + UserSkillOffsets.SKILL_LIST)
            if skill_list:
                count = self.memory.read_int32(skill_list + Il2CppOffsets.ARRAY_MAX_LENGTH)
                if count and count > 0:
                    return True
            return False
        except MemoryReadError:
            return False

    def wait_for_own_skills_loaded(self, timeout: float) -> bool:
        """Espera as skills do PRÓPRIO personagem carregarem (ver read_own_skills_loaded).

        Espelha wait_for_skills_loaded, mas sobre o sinal estrito (ignora a skill salva
        do Helper). Best-effort: retorna True ao confirmar; False no timeout."""
        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() < deadline:
            if self.read_own_skills_loaded():
                self.logger.info("Skills do personagem carregadas (sinal estrito); liberando o Helper.")
                return True
            time.sleep(self.poll_interval)
        self.logger.info(
            "wait_for_own_skills_loaded: skills não confirmaram em %.1fs.",
            timeout,
        )
        return False

    def wait_for_servers(self, timeout: float) -> list[ServerInfo]:
        """Espera servidores aparecerem na memoria apos login bem-sucedido."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            servers = self.read_servers()
            if servers:
                self.logger.info("Read %s server entries", len(servers))
                return servers
            time.sleep(self.poll_interval)
        raise TimeoutError("Timed out waiting for server list memory")

    def wait_for_characters(self, timeout: float) -> list[CharacterInfo]:
        """Espera personagens aparecerem na memoria apos selecionar servidor."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            characters = self.read_characters()
            if characters:
                self.logger.info("Read %s character entries", len(characters))
                return characters
            time.sleep(self.poll_interval)
        raise TimeoutError("Timed out waiting for character list memory")

    def wait_for_lobby_ui(
        self,
        timeout: float,
        min_entries: int = 0,
    ) -> LobbyUiStatus:
        """Espera MLobbyUI existir antes de clicar em personagem.

        UserAccount.Info.Characters pode aparecer na memoria antes da UI visual
        terminar de montar. Se clicarmos nesse intervalo, o clique cai em uma
        tela ainda em transicao. Esta espera confirma pelo menos o ponteiro do
        lobby e o botao Entrar; min_entries permite exigir itens visuais no
        array interno quando precisarmos desse diagnostico.
        """
        deadline = time.monotonic() + timeout
        last_status: LobbyUiStatus | None = None
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                status = self.read_lobby_ui_status()
                if status != last_status:
                    self.logger.info(
                        "LobbyUI status: lobby=0x%X entry_button=0x%X selected_index=%s ui_entries=%s",
                        status.lobby_ui,
                        status.character_entry_button,
                        status.selected_index,
                        len(status.character_ui_entries),
                    )
                    last_status = status
                if (
                    status.lobby_ui
                    and status.character_entry_button
                    and len(status.character_ui_entries) >= min_entries
                ):
                    return status
            except Exception as exc:
                last_error = exc
                self.logger.debug("Waiting for LobbyUI: %s", exc)
            time.sleep(self.poll_interval)
        raise TimeoutError(f"Timed out waiting for LobbyUI ready status; last_error={last_error}")

    def wait_for_game_ui(self, timeout: float) -> GameUiStatus:
        """Espera o jogo estar carregado e pronto para iniciar Helper/chat."""
        deadline = time.monotonic() + timeout
        last_status: GameUiStatus | None = None
        require_chat_enabled = bool(
            self.config.get("automation.require_chat_enabled", False)
        )
        while time.monotonic() < deadline:
            status = self.read_game_ui_status()
            if status != last_status:
                self.logger.info(
                    "GameUI status: core_ready=%s strict_ready=%s game_ui=0x%X chat=0x%X location=0x%X helper=0x%X chat_enabled=%s",
                    status.core_ready,
                    status.ready,
                    status.game_ui,
                    status.chat_frame,
                    status.location_frame,
                    status.helper_window,
                    status.chat_enabled,
                )
                last_status = status
            if status.core_ready and (status.chat_enabled or not require_chat_enabled):
                return status
            time.sleep(self.poll_interval)
        raise TimeoutError("Timed out waiting for GameUI ready status")

    @property
    def poll_interval(self) -> float:
        return float(self.config.get("timeouts.state_poll_seconds", 0.25))

    def _safe_string(self, pointer_field_address: int) -> str | None:
        """Le campo string opcional sem derrubar todo o snapshot se falhar."""
        string_ptr = self.memory.read_ptr(pointer_field_address)
        if not string_ptr:
            return None
        try:
            return self.memory.read_il2cpp_string(string_ptr)
        except MemoryReadError as exc:
            self.logger.debug("String read failed at field 0x%X: %s", pointer_field_address, exc)
            return None
