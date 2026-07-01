from __future__ import annotations

from enum import IntEnum


# Offsets extraidos do dump IL2CPP. Todos os offsets abaixo sao relativos ao
# ponteiro da instancia gerenciada, exceto os RVAs que ficam no config.json.
# Regra pratica: se temos "objeto + OFFSET", o objeto ja precisa ser um ponteiro
# runtime valido lido do processo do jogo.


class LoginState(IntEnum):
    """Valores de LoginUI.CurrentState usados para decidir o proximo passo."""

    NONE = 0
    LOADING = 1
    LOGIN = 2
    SERVER_LIST = 3
    LOGIN_FORM = 4
    ACCOUNT_LIST = 5
    OAUTH_LOADING = 6
    OAUTH_LIST = 7


class Il2CppOffsets:
    # Layout basico IL2CPP. CLASS_STATIC_FIELDS vem de Il2CppClass;
    # STATIC_INSTANCE e o primeiro campo do bloco static_fields das classes
    # MLoginUI/Game no dump usado neste projeto.
    CLASS_STATIC_FIELDS = 0xB8
    STATIC_INSTANCE = 0x0
    OBJECT_CACHED_PTR = 0x10

    # Layout de List<T> e array IL2CPP:
    # List<T> + 0x10 -> _items
    # List<T> + 0x18 -> _size
    # array + 0x18   -> max_length
    # array + 0x20   -> primeiro elemento
    LIST_ITEMS = 0x10
    LIST_SIZE = 0x18
    ARRAY_MAX_LENGTH = 0x18
    ARRAY_FIRST_ELEMENT = 0x20

    STRING_LENGTH = 0x10
    STRING_FIRST_CHAR = 0x14


class LoginUIOffsets:
    # Estado principal do login. CurrentState guia a automacao:
    # Loading, Login, LoginForm, AccountList e ServerList.
    LAST_STATE = 0x20
    CURRENT_STATE = 0x24
    CURRENT_STATE_TIME = 0x28
    LOGIN_LOCK = 0x2C
    LOGIN_USERNAME = 0x30
    LOGIN_PASSWORD = 0x38
    LOGIN_REMEMBER = 0x40
    SERVER_LIST_ACCOUNT_LEVEL = 0x44
    SERVER_LIST_ACCOUNT_SPEED_PASS = 0x48
    SERVER_LIST_ACTIVE_COUNT = 0x4C


class MLoginUIOffsets:
    # Ponteiros para objetos da UI de login. Sao usados para validar presenca de
    # paineis/botoes; interacao real deve preferir input de janela/mouse.
    CANVAS = 0x50
    SERVER_LIST_PANEL = 0x70
    SERVER_LIST_ITEM = 0x78
    SERVER_LIST_CANCEL = 0x80
    LOGGED_AS_TEXT = 0x88
    LOGIN_FORM_PANEL = 0x90
    LOGIN_FORM_USERNAME_INPUT = 0x98
    LOGIN_FORM_PASSWORD_INPUT = 0xA0
    LOGIN_FORM_REMEMBER_TOGGLE = 0xA8
    LOGIN_FORM_ENTER_BUTTON = 0xB0
    LOGIN_FORM_CANCEL_BUTTON = 0xB8
    ACCOUNT_LIST_PANEL = 0xD0
    ACCOUNT_LIST_ITEM = 0xD8
    ACCOUNT_LIST_ANOTHER_BUTTON = 0xE0


class UnityButtonOffsets:
    # UnityEngine.UI.Button : Selectable
    # private ButtonClickedEvent m_OnClick; // 0x100
    ON_CLICK = 0x100


class UnityToggleOffsets:
    # UnityEngine.UI.Toggle.m_IsOn -> estado REAL do checkbox (marcado/desmarcado).
    # E o que vale visualmente; LoginUI.LoginRemember (0x40) e outro campo e nao
    # reflete o toggle de forma confiavel.
    IS_ON = 0x120


class UnityTextOffsets:
    # UnityEngine.UI.Text.m_Text -> string com o texto exibido (legacy UI Text).
    M_TEXT = 0xE8


class UnityInputFieldOffsets:
    # UnityEngine.UI.InputField : Selectable. m_Text guarda o conteúdo digitado;
    # ler de volta serve para conferir o set_text por memória.
    M_TEXT = 0x180


class UnitySelectableOffsets:
    # UnityEngine.UI.Selectable.m_TargetGraphic, herdado por Button.
    TARGET_GRAPHIC = 0xE0


class UnityGraphicOffsets:
    # UnityEngine.UI.Graphic.m_RectTransform. O ponteiro aponta para o wrapper
    # gerenciado; posicao/tamanho finais vivem no objeto nativo do Unity.
    RECT_TRANSFORM = 0x50


class GameOffsets:
    # Pointers globais guardados em Mega.Game. Eles sao a ponte para dados
    # compartilhados: AccountList, ServerList, UserAccount, GameUI e LobbyUI.
    ACCOUNT_LIST = 0xB0
    SERVER_LIST = 0x108
    USER_ACCOUNT = 0x110
    # Build atual (dump 2026-06-04): o bloco de ponteiros de UI deslocou +0x8
    # (um campo a mais antes do _GameUI). Os tres acima permaneceram iguais.
    GAME_UI = 0x1E8
    LOBBY_UI = 0x1F0
    LOGIN_UI = 0x1F8
    HELPER_UI = 0x200
    # Mega.Game._Reconnect (estado de conexao/reconexao). Usado para refinar o
    # motivo de falha no login (erro de conexao) -- best-effort.
    RECONNECT = 0xC8
    # Mega.Game._Player (LocalCharacterBody) -- o personagem no mundo. Usado para
    # detectar quando as skills carregaram antes de ligar o Helper.
    PLAYER = 0x210
    # Mega.Game._BodyManager (BodyManager) -- CACHE (MaxCacheTime=60s) de bodies que
    # SAIRAM da view; fica VAZIO quando nada saiu recentemente. NAO e a lista de bodies
    # na tela -- para isso use VIEWPORT (abaixo). Ver BodyManagerOffsets.
    BODY_MANAGER = 0x128
    # Mega.Game.<Viewport> (Mega.Viewport // 0x120 no dump 2026-06-04) -- os objetos AO
    # VIVO na view (na tela). Viewport.ObjectList e Dictionary<int, ViewportObject> keyado
    # pelo servercode; cada ViewportBody tem Body em +0x18. Fonte certa p/ achar um colega
    # por perto (DAR PT). Ver ViewportOffsets/ViewportBodyOffsets.
    VIEWPORT = 0x120
    # Mega.Game._Scene (SceneHandler) -- gerenciador de cena/mundo. WorldIndex diz em
    # qual MAPA o personagem esta (parking multi-mapa). Ver SceneHandlerOffsets.
    SCENE_HANDLER = 0x88
    # Mega.Game._GameServer (GSConnection) -- conexao com o game server. Usado para
    # ENVIAR pacotes crus (ex.: pedir party) pelo send GSConnection.BFPIIGGMIGN, sem
    # tocar Unity (off-thread-safe). Confirmado dump 2026-06-28 (Game._GameServer // 0xE0).
    GAME_GAMESERVER = 0xE0


class SceneHandlerOffsets:
    # Mega.SceneHandler (Game._Scene @ GameOffsets.SCENE_HANDLER=0x88): cena/mundo
    # atual. WORLD_INDEX e o numero do MAPA (cruza com MAP_NAMES do backend).
    # IS_WORLD_READY sobe quando o mapa terminou de carregar (apos um /move); usado
    # para esperar a troca de mapa antes de andar ate a coordenada. Build 2026-06-21.
    WORLD_INDEX = 0x40
    IS_LOADING_WORLD = 0x39
    IS_WORLD_READY = 0x3A


class LocalCharacterBodyOffsets:
    # Mega.LocalCharacterBody: sub-objetos de dados do personagem no mundo. Eles
    # populam conforme o servidor envia os dados apos a entrada.
    SKILL = 0x198    # UserSkill (lista de skills aprendidas)
    INVENTORY = 0x1B8  # UserInventory (itens + ZEN/Ruud do personagem; ver UserInventoryOffsets)
    PARTY = 0x1C8    # UserParty (party do personagem; p/ follow simulado)
    HELPER = 0x1E8   # UserHelper (config do Helper de farm)
    # Posicao "autoritativa" do servidor (Coord*). E o que usamos para LER onde o
    # personagem esta (gate de safezone + verificar que o movimento chegou). Coord
    # e CLASSE gerenciada (ponteiro): X em +0x10, Y em +0x14 (ver CoordOffsets).
    LAST_SERVER_COORD = 0x4E0  # Coord LastServerCoordinates
    # Estado do "seguir"/auto-andar (diagnostico). Confirma que a primitiva por baixo
    # do seguir e andar-ate-Coord: o jogo seta FOLLOW_BODY e IS_FOLLOWING e, a cada
    # frame, anda em direcao a Coord do alvo. AUTO_MOVE_WORKING indica auto-andar em
    # progresso (usado para diagnosticar se o move_player_to teve efeito interno).
    AUTO_MOVE_WORKING = 0x498  # bool AutoMoveWorking
    IS_FOLLOWING = 0x4BC  # bool IsFollowing
    FOLLOW_BODY = 0x4C0   # Body* FollowBody


class BodyOffsets:
    # Mega.Body (base de CharacterBody/LocalCharacterBody): estado de movimento no
    # mundo. COORDINATES e a POSICAO ATUAL de tile (backing field da auto-property,
    # logo antes de TargetCoordinates) -- e a leitura confiavel de onde o personagem
    # esta. TARGET_COORDINATES e o destino do andar; POSITION e a posicao de mundo
    # (Vector3) usada pela renderizacao. LastServerCoordinates (0x4E0, em
    # LocalCharacterBodyOffsets) pode ficar (0,0) ate o servidor mandar a 1a posicao.
    INDEX = 0x20               # int Index
    NAME = 0x28                # string Name (para achar um Body alvo por nome)
    # BodyActions (componente de acoes/movimento). No build 2026-06-21 os metodos de
    # MOVER ate uma Coord vivem aqui (ex.: DEMAOGHIPEH(Coord)), nao mais no
    # LocalCharacterBody/Body. Caminho: player + ACTIONS -> BodyActions -> metodo.
    ACTIONS = 0xD8             # BodyActions Actions
    COORDINATES = 0x68         # Coord <Coordinates>k__BackingField (posicao atual)
    TARGET_COORDINATES = 0x70  # Coord TargetCoordinates (destino do andar)
    POSITION = 0x120           # Vector3 Position (x,y,z de mundo)


class BodyManagerOffsets:
    # Mega.BodyManager (Game._BodyManager, em GameOffsets.BODY_MANAGER=0x128): cache
    # de todos os bodies do mundo. CACHE_DATA e um Dictionary<int, HGFPOJBGLMM> e o
    # wrapper HGFPOJBGLMM tem o Body em +0x0 (struct {Body @0x0, float @0x8}).
    CACHE_DATA = 0x20      # Dictionary<int, wrapper>
    WRAPPER_BODY = 0x0     # HGFPOJBGLMM.Body (dentro do value struct da entry)


class ViewportOffsets:
    # Mega.Viewport (Game+VIEWPORT=0x120). ObjectList = Dictionary<int, ViewportObject>
    # com TODOS os objetos na view (bodies E itens), keyado pelo servercode (=
    # ViewportObject.Index). BodyCount/ItemCount sao contagens. Cada value e um
    # ViewportObject*; se for ViewportBody, o Body fica em +0x18 (ViewportBodyOffsets).
    OBJECT_LIST = 0x20    # Dictionary<int, ViewportObject>
    BODY_COUNT = 0x28
    ITEM_COUNT = 0x2C


class ViewportBodyOffsets:
    # Mega.ViewportBody : ViewportObject. Wrapper de um Body na view. Index (servercode)
    # vem da base ViewportObject @0x10; o Body de verdade fica em +0x18. (ViewportItem,
    # a outra subclasse, tem _Item em +0x18 -> filtramos lendo o nome do Body candidato.)
    INDEX = 0x10          # ViewportObject.Index (servercode); = chave do dict
    BODY = 0x18           # Body* (0/invalido se o value for um ViewportItem)


class Il2CppDictOffsets:
    # Layout de System.Collections.Generic.Dictionary<K,V> IL2CPP (campos gerenciados):
    # _entries (Entry[]) em +0x18, _count em +0x20. Cada Entry: hashCode(0), next(4),
    # key(8), value(alinhado em +0x10 quando o value tem ponteiro). ENTRY_SIZE/VALUE
    # dependem do <K,V>; aqui calibrados para <int, {Body,float}> (32 bytes/entry,
    # value em +0x10). Confirmar AO VIVO (probe loga o que leu).
    ENTRIES = 0x18
    COUNT = 0x20


class UserPartyOffsets:
    # Mega.UserParty (LocalCharacterBody.Party, em LocalCharacterBodyOffsets.PARTY=
    # 0x1C8). Para SIMULAR uma party (sem party real): InParty + Members (lista de
    # MemberInfo, cada um com Position/Map -- conhecida mesmo fora do viewport).
    IN_PARTY = 0x20            # bool InParty
    IS_LEADER = 0x21          # bool IsLeader
    LEADER = 0x28             # string Leader
    MEMBERS = 0x30            # List<MemberInfo>


class PartyMemberInfoOffsets:
    # Mega.UserParty.MemberInfo: posicao do membro e conhecida via pacotes de party
    # MESMO sem o membro estar no viewport -> e o que permite "follow" alcancar uma
    # coordenada vazia (forjar um membro com Position=alvo).
    SLOT = 0x10
    NAME = 0x18
    IS_LEADER = 0x20
    MAP = 0x38
    POSITION = 0x40           # Coord Position


class UserInventoryOffsets:
    # Mega.UserInventory (LocalCharacterBody.Inventory @ 0x1B8). Guarda os itens e as
    # MOEDAS do personagem. No dump 2026-06-04 os campos de moeda sao ofuscados
    # (auto-properties): int @0x58, uint @0x5C, int @0x60. O MInventoryWindow mostra
    # MoneyText E RuudText -> um desses e o ZEN ("dinheiro"), outro o Ruud. Teste ao vivo
    # (30/06) mostrou que 0x5C e o RUUD, nao o ZEN -> o ZEN e 0x58 ou 0x60. Palpite atual:
    # 0x58 (o ZEN costuma vir declarado logo antes do Ruud). CALIBRAR comparando os
    # candidatos (logados a cada relog / `getzen`) com o zen da tela e fixar ZEN.
    ZEN_CANDIDATES = {"f58_int": 0x58, "f5c_uint": 0x5C, "f60_int": 0x60}
    ZEN = 0x58  # int <Zen> (palpite; 0x5C confirmado = Ruud; confirmar 0x58 vs 0x60)


class CoordOffsets:
    # Mega.Coord (CLASSE gerenciada, nao struct): coordenada de tile no mapa. Por
    # ser referencia, campos/args de Coord sao ponteiros. .ctor(int x, int y).
    X = 0x10  # int X
    Y = 0x14  # int Y


class UserSkillOffsets:
    # Mega.UserSkill: lista de skills do personagem. SKILL_LIST (0x28) sai de 0 e
    # enche quando o servidor envia as skills; ACTIVE (0x40) vira != 0 logo depois.
    SKILL_LIST = 0x28  # ADLMIHFCAKD[] (skills aprendidas) -- len>0 = carregou
    ACTIVE = 0x40      # ADLMIHFCAKD _Active (skill ativa) -- != 0 = pronto


class UserHelperOffsets:
    # Mega.UserHelper.Option (ONAAPEPCDBC) guarda as skills configuradas do Helper.
    OPTION = 0x30
    # Flag "Helper ligado" (property AEBHEBLKKFG). Vai a True quando o Helper é
    # ativado (UserHelper.EnableHelper) -- usado para confirmar que o HOG ligou.
    ENABLED_FLAG = 0x20


class HelperOptionOffsets:
    # ONAAPEPCDBC.<main skill>: a skill principal do Helper. So resolve (!= 0) quando
    # as skills do personagem ja carregaram -- e exatamente a condicao do erro
    # "you don't selected any skill" do Helper.
    MAIN_SKILL = 0x18


class ReconnectOffsets:
    # Reconnect.<estado> -> enum de conexao. Valores observados no dump:
    # 0=Standby 1=Connecting 2=Logging 3=Listing 4=Entering 5=Disconnected.
    STATE = 0x20


class ReconnectState(IntEnum):
    STANDBY = 0
    CONNECTING = 1
    LOGGING = 2
    LISTING = 3
    ENTERING = 4
    DISCONNECTED = 5


class ServerListOffsets:
    # ServerList.List e uma List<T> gerenciada lida com Il2CppOffsets.
    LIST = 0x20
    SWITCH_LIST = 0x28
    LAST_SERVER_SWITCH = 0x30


class AccountListOffsets:
    # AccountList.AccountData guarda a lista de contas salvas no cliente.
    ACCOUNT_DATA = 0x20


class AccountDataOffsets:
    LIST = 0x10


class ServerEntryOffsets:
    # Wrapper da lista de servidores. BASE_SERVER aponta para o objeto real do
    # servidor; os flags ajudam a escolher um servidor disponivel.
    BASE_SERVER = 0x10
    FLAG_A = 0x18
    INT_A = 0x1C
    FLAG_B = 0x20


class ServerBaseOffsets:
    # Objeto base de servidor. Os nomes foram mantidos genericos porque o dump
    # esta ofuscado; o leitor registra todos os ints/strings para diagnostico.
    INT_18 = 0x18
    INT_1C = 0x1C
    STRING_20 = 0x20
    STRING_28 = 0x28
    STRING_30 = 0x30
    STRING_38 = 0x38
    STRING_40 = 0x40
    INT_48 = 0x48
    INT_4C = 0x4C
    INT_50 = 0x50


class UserAccountOffsets:
    # UserAccount.Info leva aos personagens. CurrentCharacter nao e escrito:
    # selecao de personagem deve acontecer pela UI normal.
    INFO = 0x20
    IS_QUITING = 0x28
    IS_ACCOUNT_STORED = 0x29
    CURRENT_CHARACTER = 0x40


class AccountInfoOffsets:
    # Token e HardwareId podem existir aqui, mas a ferramenta nao usa esses
    # campos para pular login ou forjar sessao.
    USERNAME = 0x10
    TOKEN = 0x18
    NICKNAME = 0x20
    LAST_LOGIN = 0x28
    CHARACTERS = 0x30
    HARDWARE_ID = 0x38


class CharacterInfoOffsets:
    # Dados lidos para escolher o personagem solicitado por nome, slot ou indice.
    ACCOUNT = 0x10
    SLOT = 0x18
    NAME = 0x20
    LEVEL = 0x28
    CTL_CODE = 0x2C
    CLASS = 0x30
    CHANGE_UP = 0x34
    PREVIEW = 0x38
    GUILD_STATUS = 0x40


class LobbyUIOffsets:
    # Offsets da UI do lobby/personagem. Hoje o fluxo usa memoria para validar e
    # input virtual para acionar selecao/entrada.
    CHARACTER_LIST_ITEM_PREFAB = 0x28
    CHARACTER_INFO = 0x30
    CHARACTER_CREATE_BUTTON = 0x38
    CHARACTER_ENTRY_BUTTON = 0x40
    SELECT_SERVER_BUTTON = 0x48
    QUIT_BUTTON = 0x50
    CHARACTER_UI_ARRAY = 0x60
    SELECTED_INDEX = 0x68


class LobbyCharacterUiOffsets:
    # Cada item do array MLobbyUI.BHCBPFAIHAM liga um CharacterInfo ao
    # GameObject visual criado para aquele slot. Isso ajuda a validar que a UI
    # do lobby ja montou os itens, mas a posicao final de tela ainda depende do
    # RectTransform nativo do Unity e deve ser acionada por input real.
    CHARACTER = 0x10
    GAME_OBJECT = 0x18


class GameUIOffsets:
    # Validacao de que entrou no jogo: GameUI precisa ter chat, localizacao e
    # janela Helper, conforme criterio inicial do projeto.
    CHAT_FRAME = 0x50
    LOCATION_FRAME = 0x80
    HELPER_WINDOW = 0x180


class MLocationFrameOffsets:
    # MLocationFrame (em GameUIOffsets.LOCATION_FRAME=0x80): botoes da barra de
    # localizacao. HELPER_START_BUTTON e o botao de INICIAR o Helper -- pressiona-lo
    # (Button.Press) passa pela VALIDACAO do jogo: em safezone ele RECUSA (em cidade
    # o Helper nao liga); em mapa de farm liga. E o caminho "simular o clique" em vez
    # de forcar UserHelper.EnableHelper. As imagens On/Off confirmam o estado visual.
    HELPER_START_BUTTON = 0x50     # Button HelperStartButton
    HELPER_SETTINGS_BUTTON = 0x58  # Button HelperSettingsButton
    HELPER_STATE_ON_IMAGE = 0x60   # Image HelperStateOnImage
    HELPER_STATE_OFF_IMAGE = 0x68  # Image HelperStateOffImage


class ChatFrameOffsets:
    # Bool usado como confirmacao extra de que o chat esta habilitado. (Obs.: o
    # `public bool ChatEnabled` real é 0x1D0, mas ele reflete o chat estar EXPANDIDO,
    # não "pronto para enviar" — fica False no modo memória mesmo com o envio
    # funcionando. Por isso NÃO serve de gate; o gate é a espera do mundo carregar.)
    ENABLED = 0x1A8
    # Campos da Mega.ChatFrame para enviar comando por memoria (modo sem monitor):
    # escreve o texto no InputField e INVOCA o m_OnClick do m_Submit (UnityEvent.Invoke).
    INPUT_FIELD = 0x20   # m_InputField (UnityEngine.UI.InputField)
    # ATENCAO: m_Submit.Press NAO envia (aborta em !IsInteractable com o chat
    # recolhido). O que envia e invocar o m_OnClick do m_Submit direto (bypass do
    # gate). Ver send_chat_via_memory.
    SUBMIT_BUTTON = 0x38  # m_Submit (UnityEngine.UI.Button)
