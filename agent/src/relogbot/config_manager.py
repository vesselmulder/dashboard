from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


# Mapas do MEGAMU: WorldIndex (numero do mapa, lido em memoria via
# SceneHandler.WorldIndex) -> nome de exibicao. Espelha MAP_NAMES do backend
# (dashboard_service.py). Usado no dropdown de mapa da GUI (parking multi-mapa) e
# para exibir o nome do mapa atual. Atualize aqui se o backend ganhar mapas novos.
MAPS: dict[int, str] = {
    0: "Lorencia", 1: "Dungeon", 2: "Devias", 3: "Noria", 4: "Lost Tower",
    6: "Survive", 7: "Atlans", 8: "Tarkan", 9: "Devil Square", 10: "Icarus",
    11: "Blood Castle", 12: "Blood Castle", 13: "Blood Castle", 14: "Blood Castle",
    15: "Blood Castle", 16: "Blood Castle", 17: "Blood Castle", 18: "Chaos Castle",
    19: "Chaos Castle", 20: "Chaos Castle", 21: "Chaos Castle", 22: "Chaos Castle",
    23: "Chaos Castle", 24: "Kalima 1", 25: "Kalima 2", 26: "Kalima 3", 27: "Kalima 4",
    28: "Kalima 5", 29: "Kalima 6", 30: "Castle Siege", 31: "Land of Trials",
    32: "Devil Square", 33: "Aida", 34: "Crywolf", 36: "Kalima 7", 37: "Kanturu 1",
    38: "Kanturu 2", 39: "Kanturu 3", 40: "Coliseum", 41: "Battle", 42: "Refuge",
    45: "Illusion T.", 46: "Illusion T.", 47: "Illusion T.", 48: "Illusion T.",
    49: "Illusion T.", 50: "Illusion T.", 51: "Elbeland", 52: "Blood Cast.",
    53: "Chaos Cast.", 56: "Swamp of Ca.", 57: "Raklion", 58: "Raklion",
    62: "Santa Town", 63: "Vulcanus", 64: "Duel Arena", 65: "Coliseum", 66: "Ice Temple",
    67: "Double Goer", 68: "Double Goer", 69: "Imperial G.", 70: "Imperial G.",
    71: "Imperial G.", 72: "Imperial G.", 79: "L. Market", 80: "Karutan 1",
    81: "Karutan 2", 91: "Acheron", 92: "Acheron", 95: "Deventer", 96: "Deventer",
    97: "Chaos Castle", 98: "Illusion T.", 99: "Illusion T.", 100: "Urk Mountain",
    101: "Urk Mountain", 102: "Devil Square", 110: "Nars", 112: "Ferea",
    113: "Nixies Lake", 114: "Instance Zone", 115: "Labyrinth", 116: "Deep Dungeon 1",
    117: "Deep Dungeon 2", 118: "Deep Dungeon 3", 119: "Deep Dungeon 4",
    120: "Deep Dungeon 5", 121: "Trial Area", 122: "Swamp of Dar.",
    123: "Kubera Mine 1 (Fire)", 124: "Kubera Mine 2", 125: "Kubera Mine 3 (Earth)",
    126: "Kubera Mine 4 (Wind)", 127: "Kubera Mine 5 (Dark)", 128: "Atlans Abyss 1",
    129: "Atlans Abyss 2", 130: "Atlans Abyss 3", 131: "Scorched Can.",
}


def map_name(index: int | None) -> str:
    """Nome de exibicao do mapa (WorldIndex). 'Mapa N' se desconhecido; '' se None."""
    if index is None:
        return ""
    return MAPS.get(int(index), f"Mapa {index}")


# Destinos de /move conhecidos, agrupados por mapa base. Cada base tem um
# WorldIndex (cruza com MAPS) e uma lista ORDENADA de tokens de /move. As
# "variacoes" (elbeland2, devias3...) sao teleportes para o MESMO mapa (mesmo
# WorldIndex), em locais diferentes -> o agente confirma a chegada pelo WorldIndex
# e envia o token exato no "/move <token>". Karutan 1 e 2 sao mapas distintos
# (WorldIndex 80 e 81), cada um com seu token. Os tokens vivem no SERVIDOR (nao no
# cliente): atualize aqui conforme descobrir novas variacoes no jogo.
MOVE_DESTINATIONS: list[dict[str, Any]] = [
    {"map_index": 51, "label": "Elbeland", "tokens": ["elbeland", "elbeland2", "elbeland3"]},
    {"map_index": 2, "label": "Devias", "tokens": ["devias", "devias2", "devias3", "devias4"]},
    {"map_index": 1, "label": "Dungeon", "tokens": ["dungeon", "dungeon2", "dungeon3"]},
    {"map_index": 7, "label": "Atlans", "tokens": ["atlans", "atlans2", "atlans3"]},
    {"map_index": 4, "label": "Lost Tower", "tokens": [
        "losttower", "losttower2", "losttower3", "losttower4",
        "losttower5", "losttower6", "losttower7",
    ]},
    {"map_index": 8, "label": "Tarkan", "tokens": ["tarkan", "tarkan2"]},
    {"map_index": 33, "label": "Aida", "tokens": ["aida", "aida2"]},
    {"map_index": 80, "label": "Karutan 1", "tokens": ["karutan1"]},
    {"map_index": 81, "label": "Karutan 2", "tokens": ["karutan2"]},
]


def move_base_labels() -> list[str]:
    """Rotulos dos mapas base com tokens de /move conhecidos (para o dropdown)."""
    return [d["label"] for d in MOVE_DESTINATIONS]


def tokens_for_base(label: str) -> list[str]:
    """Tokens de /move da base `label` (lista vazia se desconhecida)."""
    for d in MOVE_DESTINATIONS:
        if d["label"] == label:
            return list(d["tokens"])
    return []


def move_destination_for_token(token: str) -> dict[str, Any] | None:
    """Destino curado que contem `token` (case-insensitive), ou None. Usado para
    recarregar a config salva nos dropdowns base+variacao."""
    tok = str(token or "").strip().lower()
    if not tok:
        return None
    for d in MOVE_DESTINATIONS:
        if tok in [t.lower() for t in d["tokens"]]:
            return d
    return None


# Configuracao padrao usada quando config.json nao existe ou quando uma chave
# nova ainda nao foi salva no arquivo do usuario. O JSON final nao aceita
# comentarios, entao este dicionario e a fonte documentada dos campos.
DEFAULT_CONFIG: dict[str, Any] = {
    # Conexao com o backend Dashboard. Usado apenas pelo comando "agent"
    # (o orquestrador). api_url sem barra final; name/code sao o apelido e o
    # codigo do dono (os mesmos do painel). Apos o primeiro login o agente guarda
    # um refresh token cifrado por DPAPI em %LOCALAPPDATA%\\Dashboard,
    # entao o code pode ser removido daqui depois. config_ini_path e opcional: se
    # vazio, o agente autodetecta o config.ini do launcher.
    "backend": {
        "api_url": "",
        "name": "",
        "code": "",
        "config_ini_path": "",
        # Gatilho 2: relogar contas que cairem offline sem ser por morte
        # (offattack ativo + offline em N leituras seguidas do /dashboard/live).
        "offline_relog_enabled": True,
        "offline_reads_to_relog": 2,
    },
    # Define como localizar/abrir a janela do jogo. O launcher pode criar um
    # segundo processo; por isso o ProcessLauncher tambem procura o modulo
    # GameAssembly.dll antes de considerar que achou o processo real do Unity.
    "game": {
        "executable_path": "",
        "process_name": None,
        "working_directory": None,
        "resize_window": True,
        "window_width": 1280,
        "window_height": 720,
        # Resolução SEPARADA para o modo relog por memória (memory_ui): como a UI é
        # acionada por memória (não por pixels), a janela pode abrir bem menor para
        # economizar CPU/GPU com muitos clientes. Não confundir com window_width/height
        # (que é do caminho por clique na tela).
        "memory_ui_resize_window": True,
        "memory_ui_window_width": 800,
        "memory_ui_window_height": 600,
        "arguments": [
            "-screen-width",
            "1280",
            "-screen-height",
            "720",
            "-screen-fullscreen",
            "0",
        ],
        "window_title_hint": None,
    },
    # Dados digitados pelo fluxo normal do jogo. Nao escrevemos usuario/senha,
    # token, session ou personagem atual diretamente na memoria.
    "account": {
        "username": "",
        "password": "",
        "remember": False,
        "click_another_account_first": True,
        "use_memory_button_press": False,
        "scroll_to_another_account": True,
    },
    # Criterios de escolha. A API futura deve preencher estes campos antes de
    # iniciar o fluxo: servidor por nome/codigo/indice e personagem por
    # nome/slot/indice.
    "selection": {
        "server": {"name": None, "code": None, "index": None},
        "character": {"name": None, "slot": None, "index": 0},
    },
    # Acoes apos entrar no jogo. Mantidas independentes para poder testar login,
    # selecao de servidor e selecao de personagem sem iniciar Helper/comandos.
    # chat_commands e uma lista ordenada de comandos digitados no chat depois do
    # Helper; cada um liga/desliga separadamente. /offattack deve ficar por
    # ultimo, pois volta para a tela de login.
    "automation": {
        # Logins (minusculos) que o agente NAO deve relogar ate o usuario desmarcar
        # na GUI ("Nao relogar" no card da conta). Lido a quente do config.json
        # (cache por mtime no orquestrador) -> vale sem reiniciar o agente.
        "no_relog_logins": [],
        # Observabilidade/auto-recuperacao (GUI): reinicia o subprocesso do agente se
        # ele cair sem o usuario ter clicado Parar (cap por janela, anti crash-loop), e
        # marca "sem resposta?" se ficar sem heartbeat por heartbeat_stale_seconds.
        "auto_restart_enabled": True,
        "auto_restart_max": 5,
        "auto_restart_window_seconds": 600.0,
        "heartbeat_stale_seconds": 90.0,
        # Resiliencia sob saturacao (Parte A): se um relog crasha o cliente ou o hijack
        # demora >= saturation_capture_threshold s para capturar a main thread, o agente
        # cresce um atraso adaptativo entre relogs (ate saturation_delay_max) em vez de
        # martelar. max_clients_before_pause > 0 adia a passada inteira quando ha mais que
        # N clientes MEGAMU rodando (0 = desligado). FPS cap continua DESCARTADO (crasha).
        # ATENCAO ao limiar: nas TELAS DE MENU (login/servidor/lobby) a main thread fica
        # ociosa em codigo nativo e quase nao passa pelo GameAssembly, entao o "catch" do
        # hijack normalmente leva 3-6s mesmo com poucos clientes (baseline benigno, NAO
        # saturacao). Por isso o limiar e 10s (acima do baseline, abaixo do teto de 15s do
        # catch antes de crashar) -- 3s disparava falso positivo em quase todo relog.
        "saturation_capture_threshold": 10.0,
        "saturation_delay_max": 120.0,
        "max_clients_before_pause": 0,
        "start_helper": True,
        # Ligar o Helper de farm NO RELOG POR MEMÓRIA (memory_ui). Desligue para pular o
        # EnableHelper só no modo sem monitor (os comandos de chat, ex. /offattack, ainda
        # são enviados). Útil p/ isolar se o EnableHelper afeta a estabilidade do cliente.
        "memory_ui_start_helper": True,
        # Como o Helper é iniciado no modo memória: por padrão SIMULA O CLIQUE no botão
        # (HelperStartButton.Press) — o jogo RECUSA em safezone (em cidade o Helper não
        # liga), que é o comportamento correto. force_enable=true volta ao antigo
        # UserHelper.EnableHelper FORÇADO (liga até em safezone) — só como fallback se o
        # clique não funcionar no build.
        "memory_ui_helper_force_enable": False,
        "require_chat_enabled": False,
        "close_after_flow": False,
        # Multi-cliente seguro: o agente abre e é dono do SEU cliente; nunca anexa
        # nem fecha um MEGAMU que ele não abriu (ex.: o que o usuário abriu para
        # jogar). Fecha apenas pelo pid do próprio cliente.
        "dedicated_client": True,
        # Espera antes de pressionar HOME (o cliente pode nao aceitar o hotkey logo
        # apos a UI subir) e tempo que a tecla HOME fica pressionada (hotkey lido por
        # frame pode perder um toque instantaneo). Ajustaveis sem rebuild.
        "helper_open_delay_seconds": 1.0,
        # helper_start_delay_seconds: LEGADO. Era um delay CEGO antes de ligar o Helper;
        # hoje o gate real é por SINAL (skills carregadas) dentro de _activate_helper, que
        # também confirma e re-tenta. Mantido só p/ retrocompat (não é mais usado no fluxo).
        "helper_start_delay_seconds": 3.5,
        # Janela (por tentativa) em que o agente espera as SKILLS carregarem antes de
        # disparar o Helper. Ligar o Helper sem skill dispara "you don't selected any
        # skill" e quebra o fluxo, então é o GATE real (best-effort, adaptativo).
        "helper_skills_wait_seconds": 20.0,
        # Helper consistente — gate(skills) -> dispara -> confirma -> re-tenta (_activate_helper):
        # - require_own_skills: True usa o sinal ESTRITO (skills do PRÓPRIO personagem:
        #   UserSkill ativo/lista), ignorando a skill SALVA do Helper (Option.MainSkill),
        #   que pode estar setada ANTES das skills reais (falso-positivo -> liga cedo ->
        #   erro). False volta ao sinal frouxo (escape hatch se alguma classe não confirmar).
        # - activate_deadline_seconds: orçamento total do loop ligar+confirmar.
        # - retry_gap_seconds: pausa entre disparos sem confirmação (ex.: HOME perdido).
        # - safezone_confirm_seconds: settle após uma RECUSA do jogo (com skills prontas,
        #   recusa = provável safezone) antes de concluir que é cidade.
        # - confirm_delay_seconds: espera após disparar antes de ler o flag (as primitivas
        #   por memória já dormem ~0.3s; manter pequeno p/ não somar demais).
        "helper_require_own_skills": True,
        "helper_activate_deadline_seconds": 30.0,
        "helper_retry_gap_seconds": 1.5,
        "helper_safezone_confirm_seconds": 2.0,
        "helper_confirm_delay_seconds": 0.4,
        # GATE DO CHAT (não do Helper): espera p/ o MUNDO terminar de conectar antes de
        # ENVIAR /comando. Mandar cedo demais faz o onClick do chat por memória NÃO
        # retornar (trava a thread, cliente reinicia). Testado: 2s não bastava; ~15s
        # funcionou. O Helper NÃO espera isto (liga assim que as skills chegam). Aplica-se
        # só sem parking (o parking já assenta/confirma a chegada). 0 = sem espera.
        # Override opcional por automation.chat_world_settle_seconds (se ausente, usa este).
        "memory_ui_world_settle_seconds": 12.0,
        # Modo memória: espera o LOBBY (tela de personagens) assentar ANTES de resolver/
        # pressionar o card. Logo após entrar no lobby, com MUITOS personagens (ex.: 10),
        # o jogo está ocupado renderizando os modelos -> a main thread fica difícil de
        # capturar e o hijack do GetComponent/press PEGA a thread ocupada e DERRUBA o
        # cliente (crash ao selecionar personagem em lobbies cheios). Esperar deixa o
        # lobby calmo. Suba se ainda crashar em lobby cheio; abaixe se seus lobbies têm
        # poucos personagens. 0 = sem espera.
        "memory_ui_lobby_settle_seconds": 4.0,
        "helper_ready_extra_seconds": 4.0,  # legado (sinal de personagem carregado)
        "helper_key_hold_seconds": 0.06,
        "helper_settle_seconds": 1.5,
        "chat_open_delay_seconds": 0.35,
        "chat_send_delay_seconds": 0.12,
        # Pausa ENTRE comandos de chat. No modo memória, mandar o comando seguinte
        # (ex.: /offattack) cedo demais — enquanto o jogo ainda processa o comando
        # anterior (ex.: /dropstars, /re auto) — faz o hijack pegar o jogo ocupado e
        # DERRUBAR o cliente. Dá tempo de assentar entre comandos. Era 1.0 (curto).
        "chat_command_delay_seconds": 3.0,
        # Servidor cheio / erro de conexao: re-tenta entrar por ate este tempo
        # (re-selecionando o servidor) antes de devolver a conta pra fila. Curto de
        # proposito: em evento as contas caem por lotacao o tempo todo; melhor
        # desistir rapido e deixar o backend disparar o relog de novo do que prender
        # o agente 5 min numa conta so.
        "server_entry_budget_seconds": 15,
        # Teto curto para confirmar uma acao (login enviado -> lista de servidores;
        # servidor clicado -> lobby/personagens). Servidor instavel costuma jogar de
        # volta para a tela anterior; com teto curto + deteccao de "bounce" o agente
        # re-tenta rapido em vez de travar ~2min esperando uma tela que nao vem.
        "action_confirm_seconds": 15,
        # Se a lista de servidores ficar ilegivel (memoria corrompida em sessao
        # longa, ex.: Invalid List<T> size) durante todo o orcamento, fecha o jogo
        # para o proximo relog abrir um client limpo (cura o estado travado).
        "restart_client_on_stale_list": True,
        # Falhas SEGUIDAS de leitura da lista de servidores antes de fechar o jogo
        # na hora (sem esperar o orcamento inteiro). O estado ruim e deterministico,
        # entao poucas falhas ja confirmam. Reusado tambem para "lista nao apareceu"
        # (active_server_count==0) no watchdog de fase travada.
        "stale_list_failures_to_restart": 5,
        # Watchdog de "fase travada": se o client congelar (LoginUI.CurrentStateTime
        # parar de avancar) por este tempo, fecha o jogo para reabrir limpo em vez de
        # clicar as cegas. Distingue travado (reinicia) de servidor cheio (so timeout).
        "stuck_timeout_seconds": 8.0,
        # Pausa entre tentativas dentro do orcamento acima (clica/re-seleciona,
        # espera, tenta de novo). Curto para insistir rapido, mas > 0 para nao girar
        # em CPU nem floodar cliques.
        "server_retry_interval_seconds": 1.0,
        # Sempre tentar entrar no servidor-alvo mesmo que ele apareca cheio/
        # indisponivel (em evento as vagas abrem o tempo todo). So desiste por tempo
        # (server_entry_budget_seconds). Desligue para o comportamento antigo (pular
        # servidor indisponivel/levantar NoVip).
        "force_enter_full_server": True,
        # Servidores VIP: se o alvo estiver nessa lista e indisponivel, o agente
        # entende que a conta esta sem VIP (pula + avisa pelo backend). Ignorado
        # quando force_enter_full_server=True (cheio tambem deixa o VIP indisponivel).
        "vip_server_names": ["Sv14", "Sv15", "Sv16", "Sv17", "Sv18"],
        # FPS máximo do cliente NO MODO MEMÓRIA (memory_ui). 0 = sem limite (padrão).
        # ATENÇÃO: testado e DESABILITADO por padrão — capar o FPS (ex.: 30) DESTABILIZA
        # o main_thread_call (com o loop dormindo entre frames a thread é capturada em
        # janelas piores -> o jogo trava/crasha, principalmente ao entrar no personagem).
        # Para reduzir GPU com muitos clientes use a JANELA MENOR (game.memory_ui_window_*),
        # que é seguro. Só mexa aqui se souber o que está fazendo.
        "memory_ui_target_fps": 0,
        "chat_commands": [
            {"enabled": False, "text": "/dropstars"},
            {"enabled": False, "text": "/re auto 1807"},
            {"enabled": True, "text": "/offattack"},
        ],
        # ── Mover personagem até uma coordenada (parking em safezone) ──
        # Desliga/liga a feature inteira. Quando ligada, após o personagem estar no
        # mundo (em cidade), o agente anda até UMA coordenada SORTEADA da lista do
        # personagem (anti-detecção: nunca uma coordenada fixa). Implementado por
        # memória (IL2CPP), sem mouse/teclado -> exige memory.allow_write +
        # allow_remote_calls (o modo memory_ui já liga ambos).
        "move_enabled": False,
        # Alvo de parking POR PERSONAGEM (nome exato -> destino). Formato:
        #   {"MeuChar": {"map_index": 7, "move_token": "atlans", "coords": [[120,130],...]}}
        # map_index = WorldIndex do mapa (cruza com MAPS); move_token = o que vai no
        # "/move <token>" (varia por servidor); coords = lista [x,y] (random.choice).
        # Se o char NÃO estiver no map_index, o agente troca de mapa por memória (chama o
        # /move do CommandManager) e só então anda até a coordenada; /offattack só após
        # confirmar mapa+coord. Editável na GUI. RETROCOMPAT: o formato antigo
        # {"MeuChar": [[x,y],...]} ainda vale = sem troca de mapa (anda no mapa atual).
        "move_targets": {},
        # Alias do método de movimento (memory.method_rvas) usado no parking. Default
        # AutoMoveToCoord = LocalCharacterBody.FBEGPANMKBC(Coord, int type, bool helper):
        # liga o auto-move e o jogo dirige o char CONTÍNUO até a Coord.
        "move_method": "Move.AutoMoveToCoord",
        # Args do auto-move (FBEGPANMKBC): type=AutoMoveType (int) e helper=AutoMoveHelper
        # (bool). Default 0/False (move "manual" até a coord). Se não engatar, varra com
        # `run_agent.py moveto <x> <y> --autotype N --helper 0|1` e fixe aqui.
        "move_auto_type": 0,
        "move_auto_helper": False,
        # Quão perto do alvo basta chegar (em tiles) para considerar "chegou". O
        # auto-andar do jogo também usa uma distância de parada; manter >0.
        "move_distance": 1,
        # Jitter (±N tiles) somado ao alvo sorteado, para variar o ponto exato e não
        # parar sempre no mesmo pixel. 0 = sem jitter (usa a coordenada da lista).
        "move_jitter": 1,
        # Raio (tiles) da "mesma região" para decidir TELEPORTAR (/move) vs só ANDAR.
        # elbeland e elbeland3 dividem o WorldIndex, então a memória não distingue a
        # variação — mas a safezone fica LONGE do spot, então a distância distingue:
        # - dentro da tolerância pequena (move_distance+move_jitter) -> nem anda (já no spot);
        # - dentro deste raio (ainda na ÁREA de farm) -> SÓ anda de volta, sem /move
        #   (evita re-teleportar enquanto o helper farma e afasta o char alguns tiles);
        # - fora deste raio (longe = safezone/variação errada) -> /move e depois anda.
        # Regra de tuning: MAIOR que o quanto o helper te afasta do spot; MENOR que a
        # distância até a safezone (senão um char morto na safezone seria visto como "na
        # região" e nunca trocaria p/ elbeland3). 0 = desliga (sempre /move fora do spot).
        "move_same_region_radius": 40,
        # Tempo máximo (s), POR TENTATIVA, esperando o personagem chegar ao alvo (poll
        # da posição). Generoso porque caminhadas longas levam mais que 20s; o
        # wait_until_arrived desiste antes se a posição travar (no_progress). Esgotar
        # todas as tentativas sem confirmar o spot faz o relog falhar (parking_failed).
        "move_arrival_timeout_seconds": 90.0,
        # Quantas vezes tentar mover+confirmar a chegada a uma coordenada configurada
        # antes de desistir. Se NENHUMA tentativa confirmar o spot, o relog falha como
        # "parking_failed" e o /offattack NÃO é enviado (nunca /offattack fora do spot);
        # o orquestrador re-tenta e, persistindo, marca a conta como problemática.
        "move_max_attempts": 3,
        # Anti-detecção: quando um personagem COM coordenada de parking MORRE, o agente
        # NÃO o reloga na hora (voltar na hora ao mesmo spot é padrão de bot óbvio).
        # Segura o relog por ~1h (com jitter ±). Só vale para parking chars; personagem
        # sem coordenada segue como hoje (morte = não reloga).
        "parking_death_delay_seconds": 3600.0,
        "parking_death_delay_jitter_seconds": 900.0,
        # DAR PT (party) ao grupo. MASTER (gate geral): quando ligado, ao relogar (depois do
        # parking e do /re auto, antes do /offattack) TODO char do grupo santa que NÃO está em
        # PT PEDE para ENTRAR na PT do seu grupo (campo santa_group do backend). Mecânica do
        # jogo: quem está FORA da PT entra PEDINDO (com a MESMA senha do /re auto), sem depender
        # de líder; o 1º que pedir forma a PT, os demais entram pedindo (a liderança troca a cada
        # relog -> NÃO há líder fixo). O orquestrador (que tem o /dashboard/live) passa os colegas
        # do mesmo santa_group (anchor 1º, p/ convergir numa só PT) em selection.character.
        # party_mates; o agente pede a um por perto até entrar (pacote off-thread). Best-effort:
        # nunca quebra o relog. Só vale p/ contas COM santa_group (as santa). Toggle na aba
        # "Cadastro de Contas".
        "party_enabled": False,
        # Grupos santa (números santa_group) DESLIGADOS para PT. Vazio = todos os grupos ligados
        # quando party_enabled. O toggle por grupo (aba de contas) edita esta lista.
        "party_groups_off": [],
        # Segundos que o DAR PT espera o colega aparecer no mundo (viewport) antes de desistir.
        # Logo após entrar, o servidor pode não ter mandado os bodies vizinhos ainda; tenta
        # algumas vezes dentro desse orçamento. Some na latência de cada relog santa quando
        # nenhum colega está visível, então mantenha curto.
        "party_wait_seconds": 6.0,
        # ZEN baixo: ao relogar, o agente lê o ZEN ("dinheiro") do personagem e AVISA no
        # Telegram (via backend) quando fica ABAIXO deste limiar. Só notifica — não muda o
        # relog/parking. (O char às vezes não consegue mover por falta de zen.)
        "low_zen_threshold": 100000000,
        # Cooldown (s) do aviso de ZEN baixo POR CONTA, p/ não spammar (a conta reloga toda
        # hora). Default 6h. Reseta no restart do agente (re-avisa 1×).
        "low_zen_notify_cooldown_seconds": 21600,
    },
    # Leitura de memoria. Os RVAs sao somados com base(GameAssembly.dll), porque
    # ASLR muda o endereco real a cada execucao. Escrita/chamadas remotas ficam
    # desligadas por padrao para reduzir risco de crash.
    "memory": {
        "gameassembly_module": "GameAssembly.dll",
        "allow_write": False,
        "allow_remote_calls": False,
        "type_info_rvas": {
            # RVAs do dump 2026-06-05 (GameAssembly.dll PE timestamp 2026-06-03).
            # Os offsets de campo (offsets.py) nao mudaram neste build; so os RVAs.
            "Mega.MLoginUI": 0x054962D8,
            "Mega.Game": 0x054A3188,
        },
        "method_rvas": {
            # RVAs do dump 2026-06-05 (GameAssembly.dll PE timestamp 2026-06-03).
            "UnityEngine.UI.Button.Press": 0x04629B20,
            "UnityEngine.Events.UnityEvent.Invoke": 0x04563500,
            # Acionamento da UI por memória (modo sem monitor): set_text nos campos
            # de login, set_isOn no "lembrar". Nomes Unity estáveis entre patches.
            "UnityEngine.UI.InputField.set_text": 0x04646BF0,
            "UnityEngine.UI.Toggle.set_isOn": 0x048488E0,
            # Seleção de servidor/personagem por memória: percorre a hierarquia de UI
            # (linhas/cards instanciados) e pega o Button via Component.GetComponent.
            # IMPORTANTE: usar o RVA EXATO do overload GetComponent(Type) (em
            # Component), pois o dump colapsa overloads de mesmo nome.
            "UnityEngine.Component.GetComponent": 0x045461C0,
            "UnityEngine.GameObject.get_transform": 0x0454A490,
            "UnityEngine.Transform.get_childCount": 0x04559D00,
            "UnityEngine.Transform.GetChild": 0x0455A230,
            "UnityEngine.Object.get_name": 0x0454EC70,
            "UnityEngine.Component.get_gameObject": 0x04546170,
            "UnityEngine.Transform.get_parent": 0x04558670,
            # Chat por memória: set_text no InputField + Invoke do m_OnClick do
            # m_Submit (UnityEvent.Invoke, já listado acima). NÃO usar Button.Press
            # (aborta em !IsInteractable com o chat recolhido) nem onSubmit/onEndEdit
            # (o ChatFrame não os escuta). Detalhes em send_chat_via_memory.
            # Ligar o Helper de farm por memória (equivalente ao HOME). Nome ofuscado
            # (muda a cada build) -> usamos um alias estável e re-resolvemos por xref
            # da string em method_rva_strings (ver scripts/update_rvas.py).
            "UserHelper.EnableHelper": 0x004577B0,
            # Forçar runInBackground (rodar em segundo plano sem pausar a main thread
            # quando o MEGAMU perde o foco). Nome Unity estável -> resolve por nome.
            "UnityEngine.Application.set_runInBackground": 0x045088B0,
            # Limitar o FPS do cliente no modo memória. Com MUITOS clientes rodando, o
            # GPU satura: o present/swap de um cliente em 2º plano BLOQUEIA (main thread
            # presa em ntdll) e o loop congela -> main_thread_call não captura. Capar o
            # FPS reduz a carga de GPU e destrava. Ver automation.memory_ui_target_fps.
            "UnityEngine.Application.set_targetFrameRate": 0x04508E50,
            # ── Movimento por memória: andar até uma Coord (parking em safezone) ──
            # Construtor de Mega.Coord (classe gerenciada). Cria a coordenada-alvo:
            # Coord..ctor(this, int x, int y) -> rcx=obj, rdx=x, r8=y. Auto-resolve no
            # update_rvas por classe+assinatura (.ctor(int,int) é único).
            "Mega.Coord..ctor": 0x003A1520,
            # AUTO-MOVE (build 2026-06-21): LocalCharacterBody.FBEGPANMKBC(Coord
            # destination, int type, bool helper) -> liga o auto-move (escreve
            # AutoMoveWorking@0x498/Type@0x49C/Helper@0x4A0) e o jogo dirige o char
            # CONTÍNUO até a Coord. Chamada NO PLAYER: rcx=player, rdx=coord, r8=type,
            # r9=helper (sem XMM). RVA do dump 2026-06-21; o update_rvas re-resolve por
            # method_rva_field_writes (quem escreve 0x498/0x49C/0x4A0 -> 1 resposta).
            "Move.AutoMoveToCoord": 0x00B4A160,
            # ── Trocar de MAPA por memória (parking multi-mapa) ──
            # move_to_map() envia "/move <token>" PELO CHAT por padrão (mesma via do
            # /offattack, send_chat_via_memory) — NÃO precisa de RVA dedicado. O "/move" é
            # comando de servidor, igual ao /offattack. "CommandManager.MoveCmd" é um
            # fast-path OPCIONAL (handler direto, static bool(string)): se um dia for
            # descoberto/validado (run_agent.py cmdmove <token> --rva 0x...; o certo muda o
            # WorldIndex/posição), some o RVA aqui. NÃO use a âncora "/move " em
            # method_rva_strings: foi verificado que essa string NÃO é referenciada por
            # nenhum método de CommandManager (o update_rvas não a resolveria; daria
            # ambíguo/ausente). Por isso o caminho padrão é o chat.
            # ── Party (PT) por pacote off-thread ──
            # "GSConnection.BFPIIGGMIGN" = o SEND de rede (void(byte[] lpData, bool priority,
            # bool immediate)). request_party_by_nick monta o pacote {3A 05 8B SC_HI SC_LO}
            # (opcode 0x8B = request party; SC = Body.Index do alvo) e o envia por
            # off_thread_call (não toca Unity -> sem hijack). "UserParty.LHPGHADHCDO" = o
            # party-leave (static void(int slot)). Ambos OFUSCADOS (mudam por build): RVA do
            # dump 2026-06-28. BFPIIGGMIGN talvez resolvível por assinatura
            # (GSConnection + void(byte[],bool,bool)); LHPGHADHCDO é ambíguo (vários static
            # void(int) em UserParty) -> re-resolver pelo dump a cada update. Ver
            # docs do relatório de party.
            "GSConnection.BFPIIGGMIGN": 0x01126850,
            "UserParty.LHPGHADHCDO": 0x013D3EC0,
        },
        # Métodos com NOME OFUSCADO (mudam a cada build): o update_rvas re-resolve o RVA
        # por xref da string literal estável que o método referencia (não pelo nome).
        "method_rva_strings": {
            "UserHelper.EnableHelper": "Helper is enabled",
        },
        # Resolvidos por CLASSE + ASSINATURA (nome ofuscado muda por build; classe e tipos
        # dos params são estáveis). Coord..ctor é único -> auto.
        "method_rva_signatures": {
            "Mega.Coord..ctor": {"class": "Coord", "method": ".ctor", "params": ["int", "int"]},
        },
        # Resolvidos por CLASSE + ASSINATURA + CAMPOS QUE A FUNÇÃO ESCREVE (desambigua
        # overloads de mesma assinatura lendo os bytes da função no GameAssembly.dll). O
        # AUTO-MOVE é o (Coord,int,bool) de LocalCharacterBody que escreve AutoMoveWorking
        # (0x498)/Type(0x49C)/Helper(0x4A0) -> 1 resposta certa por build.
        "method_rva_field_writes": {
            "Move.AutoMoveToCoord": {
                "class": "Mega.LocalCharacterBody",
                "params": ["Coord", "int", "bool"],
                "writes": ["0x498", "0x49C", "0x4A0"],
            },
        },
    },
    # Coordenadas usam uma resolucao "de desenho" 1280x720. Antes de clicar,
    # WindowController converte para o tamanho real da area cliente da janela.
    "input": {
        "design_width": 1280,
        "design_height": 720,
        "click_delay_seconds": 0.15,
        "field_focus_delay_seconds": 0.25,
        # Movimento de mouse "humano": em vez de teleportar o cursor ao alvo, move
        # em passos com leve curva/variacao de velocidade, e randomiza um pouco o
        # ponto exato do clique (sem sair do botao). Desligue com human_mouse=false.
        "human_mouse": True,
        "human_move_duration_seconds": 0.18,  # tempo aproximado do trajeto
        "human_move_jitter_px": 3,            # curvatura do trajeto (design px)
        "click_jitter_px": 4,                 # raio de aleatoriedade do ponto final (design px)
        # Area clicavel por alvo (meia-extensao [hx, hy] em design px): o clique e
        # sorteado dentro dela, recuado de click_hitbox_margin_px das bordas, para
        # variar a posicao sem nunca clicar fora do botao. Alvos nao listados usam
        # o quadrado de click_jitter_px (comportamento antigo).
        # Modo sem monitor (headless): todo o input vai por mensagens direto à
        # janela do jogo (PostMessage), sem cursor físico, sem exigir foreground e
        # sem captura de tela. A humanização (trajeto, jitter, tempos) é preservada
        # no caminho por mensagens. keyboard_messages=False mantém o teclado por
        # SendInput (exige foreground) caso o cliente ignore WM_CHAR/WM_KEYDOWN.
        "headless": {
            "enabled": False,
            "keyboard_messages": True,
            "skip_bring_to_front": True,
        },
        # Modo sem monitor por MEMÓRIA (IL2CPP): aciona a UI do login direto na
        # memória (Button.Press/set_text/set_isOn na main thread), dispensando
        # mouse/teclado/foreground/monitor. É o caminho que FUNCIONA (o headless por
        # mensagens acima não, pois o cliente lê input por Raw Input). Ligar implica
        # memory.allow_write + allow_remote_calls. Ver docs/agente-monitores-desligados.md.
        # É o ÚNICO modo suportado pela GUI (o caminho por clique é fallback avançado
        # só via config.json), por isso vem LIGADO por padrão.
        "memory_ui": {
            "enabled": True,
        },
        "click_hitbox_margin_px": 3,
        "click_hitboxes": {
            "username": [110, 14],
            "password": [110, 14],
            "enter": [70, 18],
            "another_account": [120, 22],
            # Linhas de servidor/personagem NAO entram aqui de proposito: clicam no
            # ponto exato (jitter de posicao na lista pegava a linha vizinha e
            # conectava no servidor errado).
        },
        "login_form": {
            # Na tela com contas salvas, a lista fica no painel esquerdo.
            # Valores abaixo foram calibrados pela imagem 1280x720 enviada:
            # painel aproximado x=77..407, y=260..700, duas contas por linha.
            "another_account": [235, 646],
            "another_account_use_visual_detection": True,
            # Painel inteiro de contas: poucas contas = botao alto; muitas = baixo
            # apos rolar. O detector distingue o botao dos cartoes pela coluna central.
            "another_account_visual_region": [60, 250, 420, 705],
            "save_visual_debug_screenshots": False,
            "visual_debug_dir": "logs",
            "account_list_use_window_messages": True,
            "account_list_allow_physical_fallback": False,
            "account_list_use_drag": False,
            "account_list_require_physical_hover": True,
            "account_list_use_physical_wheel": True,
            "another_account_use_physical_click": True,
            # Ponto usado apenas para deixar o cursor em cima do ScrollRect da
            # lista antes de enviar wheel. Ele precisa ficar dentro dos cards
            # de contas; a borda/barra em x~405 pode nao receber scroll no
            # Unity, entao usamos o centro horizontal da lista.
            "account_list_scroll_anchor": [235, 470],
            "account_list_drag_start": [235, 665],
            "account_list_drag_end": [235, 285],
            "account_list_drag_attempts": 4,
            "account_list_columns": 2,
            "account_list_visible_rows": 7,
            # Geometria do grid de contas (coords cliente 1280x720) para CALCULAR a
            # posicao do botao "Outra Conta" a partir do numero de contas lido da
            # memoria (robusto, sem depender de cor). O botao fica logo abaixo da
            # ultima linha de contas. Se a lista estourar (rows > visible_rows), cai
            # no fluxo de rolagem + deteccao visual.
            "account_list_grid_first_row_y": 220,   # topo da 1a linha de cartoes
            "account_list_grid_card_height": 48,    # altura de um cartao de conta
            "account_list_grid_row_spacing": 10,    # espaco vertical entre linhas
            "account_list_button_gap": 18,          # espaco entre a lista e o botao
            "account_list_button_height": 48,       # altura do botao "Outra Conta"
            "account_list_grid_center_x": 235,      # centro X do painel/botao
            "account_list_scroll_notches_per_row": -4,
            "account_list_min_scroll_notches": -10,
            "account_list_max_scroll_notches": -120,
            "account_list_force_bottom_scroll_notches": -80,
            "account_list_retry_scroll_notches": -20,
            "account_list_scroll_extra_rows": 10,
            "account_list_scroll_pulse_notches": -6,
            "account_list_scroll_pulse_delay_seconds": 0.04,
            "account_list_scroll_settle_seconds": 0.5,
            "account_list_click_attempts": 3,
            "another_account_click_sweep": [[235, 646]],
            # Tela LoginForm real, conforme screenshot 1280x720. Importante:
            # estes pontos sao da area cliente do jogo, sem a barra de titulo
            # da janela. Na screenshot completa, subtraimos cerca de 30 px no Y.
            "username": [240, 301],
            "password": [240, 350],
            "remember": [70, 391],
            "enter": [335, 410],
        },
        # Pontos de clique visual usados depois que a memoria ja validou que as
        # listas existem. A selecao em si continua sendo input real da UI.
        "server_list": {
            # Tela ServerList real, conforme screenshot 1280x720. Coordenadas
            # tambem sao da area cliente, sem barra de titulo.
            "first_item": [235, 198],
            "row_height": 43,
            "visible_rows": 10,
            "scroll_anchor": [382, 430],
            "scroll_notches_per_row": -3,
            "scroll_pulse_notches": -4,
            "scroll_pulse_delay_seconds": 0.04,
            "scroll_settle_seconds": 0.4,
            "confirm_with_enter": True,
        },
        "character_list": {
            # Tela de personagens 1280x720: os personagens clicaveis ficam nos
            # cards da direita, abaixo do titulo "PERSONAGENS". A area grande
            # da esquerda e apenas a pre-visualizacao do personagem e nao entra
            # no jogo quando clicada.
            #
            # Todas as coordenadas aqui sao da area cliente da janela, ou seja,
            # sem contar a barra de titulo do Windows. slot_points vence o
            # calculo por linha quando conhecemos um slot especifico lido da
            # memoria em UserAccount.CharacterInfo.Slot.
            "slot_points": {"0": [960, 110]},
            "first_item": [960, 110],
            "row_height": 78,
            # Rolagem da lista de personagens: se o alvo estiver abaixo da dobra
            # (index >= visible_rows), rola ate o fim e mira contando de baixo
            # (igual a lista de servidores). Ajustaveis sem rebuild.
            "visible_rows": 7,
            "scroll_anchor": [1035, 360],
            "scroll_pulse_notches": -3,
            "scroll_pulse_delay_seconds": 0.04,
            "scroll_settle_seconds": 0.4,
            "entry_button": [1110, 650],
            "select_delay_seconds": 0.5,
            "entry_delay_seconds": 0.2,
            "entry_wait_after_action_seconds": 4.0,
            "entry_use_button_fallback": False,
            "entry_try_enter_fallback": False,
            "entry_try_extra_slot_click_fallback": True,
            "double_click_gap_seconds": 0.12,
            "confirm_with_enter": False,
        },
    },
    "timeouts": {
        "process_start_seconds": 30,
        "window_seconds": 30,
        "gameassembly_seconds": 300,
        "mloginui_seconds": 90,
        "loading_seen_seconds": 60,
        "login_screen_seconds": 120,
        "login_form_seconds": 30,
        # Confirmacao do LoginForm apos acionar "Outra Conta" por memoria. A tela de
        # login fica ociosa (sem foco/animacao) e tick devagar: a transicao
        # LOGIN->LOGIN_FORM pode levar bem mais que os 3s antigos. Sob esse teto baixo
        # o agente desistia e nao preenchia. Ver _open_login_form_if_needed.
        "login_form_confirm_seconds": 12,
        "server_list_seconds": 120,
        "lobby_seconds": 120,
        "game_ui_seconds": 180,
        "state_poll_seconds": 0.25,
        "inspect_ready_seconds": 60,
    },
    # Humanizacao: varia tempos (delays/digitacao) e posicao de clique para o relog
    # nao formar padroes perfeitos que delatam automacao. enabled=false volta ao
    # comportamento deterministico. Ver humanize.Humanizer.
    "humanization": {
        "enabled": True,
        "timing_jitter_frac": 0.3,            # +/-30% nos delays roteados
        "min_delay_floor_seconds": 0.03,      # piso de seguranca
        "typing_fast_seconds": 0.06,
        "typing_slow_seconds": 0.16,
        "typing_pause_probability": 0.08,     # chance de pausa "pensando" entre teclas
        "typing_pause_seconds": [0.25, 0.6],
        "reaction_pause_probability": 0.5,    # chance de micro-pausa antes do clique
        "reaction_pause_seconds": [0.05, 0.22],
    },
    "debug": True,
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Mescla config do usuario com DEFAULT_CONFIG preservando chaves novas."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


@dataclass(frozen=True)
class AppConfig:
    """Acesso seguro a config por caminhos como 'input.login_form.username'."""

    path: Path
    data: dict[str, Any]

    @property
    def debug(self) -> bool:
        return bool(self.data.get("debug", False))

    def get(self, dotted_path: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted_path.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def timeout(self, name: str) -> float:
        return float(self.get(f"timeouts.{name}", DEFAULT_CONFIG["timeouts"][name]))


class ConfigManager:
    @staticmethod
    def load(path: str | Path) -> AppConfig:
        """Carrega config.json e completa campos ausentes com DEFAULT_CONFIG."""
        config_path = Path(path).resolve()
        if not config_path.exists():
            config_path.write_text(
                json.dumps(DEFAULT_CONFIG, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            raise FileNotFoundError(
                f"Config not found. A template was created at {config_path}. "
                "Fill executable_path, username and password, then run again."
            )

        with config_path.open("r", encoding="utf-8") as handle:
            user_config = json.load(handle)

        merged = _deep_merge(DEFAULT_CONFIG, user_config)
        return AppConfig(path=config_path, data=merged)
