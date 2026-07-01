# Referencia de Configuracao

Este arquivo explica o papel de cada campo de `config.json`.

Regra do projeto: sempre que um campo novo for criado, ele deve ser documentado
aqui no mesmo commit. Isso evita calibracao "magica" perdida no codigo.

## Formato de coordenadas

Todas as coordenadas em `input` usam a base `input.design_width` x
`input.design_height`, hoje `1280x720`. O `WindowController` converte esses
pontos para o tamanho real da area cliente da janela.

Area cliente significa a parte interna do jogo, sem contar borda ou barra de
titulo do Windows.

## `backend`

Bloco usado apenas pelo comando `agent` (o orquestrador que liga ao
Dashboard). Os comandos `run`/`inspect` ignoram este bloco.

- `api_url`: URL base do backend, sem barra final (ex.: `https://app.up.railway.app`).
  Aceita `http` apenas em `localhost`/`127.0.0.1`; qualquer host remoto exige HTTPS.
- `name`: apelido do dono no Dashboard (o mesmo do painel).
- `code`: codigo do dono. Usado so no primeiro login; depois o agente guarda um
  refresh token cifrado por DPAPI em `%LOCALAPPDATA%\Dashboard`, e o
  `code` pode ser removido do arquivo. Por isso `config.json` nao deve ser versionado.
- `config_ini_path`: caminho do `config.ini` do launcher MEGAMU. Se vazio, o agente
  autodetecta (variavel `MEGAMU_CONFIG_FILE`, caminho memorizado e locais comuns).
- `offline_relog_enabled`: liga o **gatilho 2** — relogar contas que cairam offline
  sem ser por morte. O agente identifica isso sozinho via `GET /dashboard/live`
  (offattack ativo + `online=false` + `last_death_at` inalterado). `true` por padrao.
- `offline_reads_to_relog`: quantas leituras seguidas offline antes de relogar
  (padrao 2; evita relog por oscilacao momentanea).

O agente identifica **quais contas relogar a partir do backend**, sem cadastro manual:
gatilho 1 = offattack vencido (`GET /agent/offattack/expired`); gatilho 2 = queda
offline sem morte (acima). So precisa das **senhas** cadastradas localmente.

As senhas das contas do jogo **nao** ficam aqui: sao guardadas localmente por
`relogbot creds add <login>` (store cifrado por DPAPI) e digitadas no login do jogo
durante o relog.

## `game`

- `executable_path`: caminho do executavel que inicia o jogo ou launcher.
- `process_name`: nome do processo real do jogo. Use quando o launcher abre
  outro `.exe`; se for `null`, o processo aberto por `executable_path` e usado.
- `working_directory`: pasta de trabalho ao iniciar o jogo. Se `null`, usa a
  pasta do executavel.
- `resize_window`: quando `true`, redimensiona a area cliente depois que a UI de
  login esta pronta.
- `window_width`: largura alvo da area cliente.
- `window_height`: altura alvo da area cliente.
- `arguments`: argumentos enviados ao processo ao iniciar. Os argumentos atuais
  tentam abrir em `1280x720` sem fullscreen.
- `window_title_hint`: texto opcional para ajudar a encontrar a janela correta.

## `account`

- `username`: usuario digitado no campo de usuario da UI normal.
- `password`: senha digitada no campo de senha da UI normal. Este campo fica em
  `config.json`, que nao deve ser versionado.
- `remember`: estado desejado do checkbox "lembrar de mim".
- `click_another_account_first`: permite abrir o formulario mesmo quando a
  memoria ainda reporta `LOGIN`, mas a tela visivel e a lista de contas salvas.
- `use_memory_button_press`: recurso experimental para acionar o botao "Outra
  Conta" por chamada IL2CPP. Deve ficar `false` no uso normal, porque chamada
  remota ja causou crash no jogo.
- `scroll_to_another_account`: quando `true`, rola a lista de contas salvas ate
  o fim antes de clicar em "Outra Conta".

## `selection.server`

- `name`: nome preferido do servidor, como `Sv1` ou `Hunting`.
- `code`: codigo numerico do servidor lido da memoria.
- `index`: indice da entrada na lista lida da memoria. E usado apenas quando
  `name` e `code` nao foram definidos.

Prioridade de escolha: `name`, depois `code`, depois `index`, depois primeiro
servidor visivel/disponivel.

## `selection.character`

- `name`: nome preferido do personagem.
- `slot`: slot do personagem lido da memoria.
- `index`: indice na lista de personagens lida da memoria.

Prioridade de escolha: `name`, depois `slot`, depois `index`, depois primeiro
personagem disponivel.

## `automation`

- `start_helper`: pressiona `HOME` depois de entrar no jogo.
- `chat_commands`: lista ordenada de comandos digitados no chat depois do helper.
  Cada item e `{"enabled": bool, "text": "...", "status": [...]}` e liga/desliga
  separadamente. Sao enviados de cima para baixo. `/offattack` deve ser o **ultimo**,
  pois deixa o personagem farmando e volta para a tela de login. Editavel pela GUI (aba
  "Conexao & Jogo"). Substitui o antigo booleano `send_offattack`.
  - `status` (opcional): lista de `status_geral` em que o comando vale (ex.:
    `["farm - elemental"]`). **Vazio/ausente = enviado em todos os status.** O status
    vem do backend no relog; na GUI use o botao "Status" de cada comando para marcar
    a partir dos status existentes. Em `run`/Testar (sem status conhecido) os comandos
    com filtro de status sao pulados.
- `helper_open_delay_seconds`: espera **antes** de pressionar `HOME` (padrao 1.0s).
  Logo apos a UI subir o cliente pode nao aceitar o hotkey; suba este valor se o
  helper nao abrir.
- `helper_key_hold_seconds`: tempo que a tecla `HOME` fica pressionada (padrao
  0.06s). Hotkey lido por frame pode perder um toque instantaneo; suba se preciso.
- `helper_settle_seconds`: espera apos o `HOME` antes do 1o comando (padrao 1.5s);
  evita perder o primeiro comando enquanto o helper ainda abre.
- `chat_open_delay_seconds`: espera apos abrir o chat (Enter) antes de digitar (0.35s).
- `chat_send_delay_seconds`: espera apos digitar antes de enviar (Enter) (0.12s).
- `chat_command_delay_seconds`: pausa entre um comando e o proximo (padrao 1.0s).
- `server_entry_budget_seconds`: servidor cheio / erro de conexao -> re-tenta entrar
  (re-selecionando o servidor) por ate este tempo antes de devolver a conta pra fila
  (padrao 300s). O agente le a tela atual a cada volta (servidor/conta/loading).
- `vip_server_names`: lista dos servidores VIP (padrao `Sv14..Sv18`). Se o servidor-alvo
  estiver nessa lista e aparecer indisponivel, o agente entende que a conta esta **sem VIP**,
  pula e avisa pelo backend (Telegram).
- `require_chat_enabled`: quando `true`, exige que a validacao estrita do chat
  esteja ativa antes de continuar.
- `close_after_flow`: quando `true`, fecha a janela ao terminar o fluxo.

## `memory`

- `gameassembly_module`: nome do modulo Unity IL2CPP a aguardar e usar como base
  de RVAs.
- `allow_write`: trava de seguranca para escrita em memoria. Deve permanecer
  `false`.
- `allow_remote_calls`: trava de seguranca para chamadas remotas IL2CPP. Deve
  permanecer `false` no fluxo normal.
- `type_info_rvas.Mega.MLoginUI`: RVA do `TypeInfo` de `Mega.MLoginUI`.
- `type_info_rvas.Mega.Game`: RVA do `TypeInfo` de `Mega.Game`.
- `method_rvas.UnityEngine.UI.Button.Press`: RVA do metodo `Button.Press`, usado
  somente se chamadas remotas forem habilitadas.
- `method_rvas.UnityEngine.Events.UnityEvent.Invoke`: RVA do metodo
  `UnityEvent.Invoke`, usado somente como fallback experimental.

## `input`

- `design_width`: largura base usada para calibrar coordenadas.
- `design_height`: altura base usada para calibrar coordenadas.
- `click_delay_seconds`: pausa apos cada clique.
- `field_focus_delay_seconds`: pausa depois de focar campos de texto.

## `input.login_form`

- `account_list_grid_*` (`first_row_y`, `card_height`, `row_spacing`,
  `button_gap`, `button_height`, `grid_center_x`): geometria do grid de contas
  (coords cliente 1280x720) usada para **calcular** o ponto do botao "Outra Conta"
  a partir do **numero de contas** lido da memoria. O botao fica logo abaixo da
  ultima linha; com a contagem e o grid, o agente mira direto (sem depender de cor).
  Se a lista estoura a area visivel (`rows > account_list_visible_rows`), cai no
  fluxo de rolagem + deteccao visual.
- `another_account`: ponto fixo do botao "Outra Conta" depois que a lista foi
  rolada ate o final (fallback do caminho de muitas contas).
- `another_account_use_visual_detection`: tenta localizar visualmente o botao
  antes de usar ponto fixo.
- `another_account_visual_region`: retangulo `[x1, y1, x2, y2]` onde o detector
  procura o botao. Padrao `[60, 250, 420, 705]` cobre o **painel inteiro** (poucas
  contas = botao mais alto; muitas = mais baixo apos rolar). O detector distingue o
  botao dos cartoes de conta pela **coluna central solida** (a linha de 2 contas tem
  uma calha vazia no centro). Se a regiao configurada falhar, ha re-tentativa
  automatica no painel inteiro.
- `save_visual_debug_screenshots`: salva prints de debug do detector visual.
- `visual_debug_dir`: pasta onde prints de debug visual sao salvos.
- `account_list_use_window_messages`: permite usar mensagens Win32 para cliques
  e wheel quando isso for seguro.
- `account_list_allow_physical_fallback`: permite usar mouse fisico na ultima
  tentativa se mensagens de janela falharem.
- `account_list_use_drag`: habilita arrasto da lista. No fluxo atual fica
  `false`, porque arrastar pode selecionar uma conta salva sem querer.
- `account_list_require_physical_hover`: move o cursor fisico para cima da lista
  antes do wheel. Necessario porque o Unity depende do hover correto no
  `ScrollRect`.
- `account_list_use_physical_wheel`: envia wheel fisico em vez de apenas
  `PostMessage`.
- `another_account_use_physical_click`: usa clique fisico no botao "Outra Conta"
  depois do scroll.
- `account_list_scroll_anchor`: ponto dentro da lista de contas usado para hover
  e wheel. Deve ficar dentro dos cards, nao na borda ou barra lateral.
- `account_list_drag_start`: ponto inicial de arrasto, usado apenas se drag for
  habilitado.
- `account_list_drag_end`: ponto final de arrasto, usado apenas se drag for
  habilitado.
- `account_list_drag_attempts`: numero de arrastos quando drag esta habilitado.
- `account_list_columns`: quantidade de colunas de contas salvas visiveis.
- `account_list_visible_rows`: quantidade estimada de linhas visiveis.
- `account_list_scroll_notches_per_row`: quantos notches de wheel equivalem a
  uma linha de contas.
- `account_list_min_scroll_notches`: scroll minimo para tentar revelar o botao.
- `account_list_max_scroll_notches`: limite maximo de scroll para evitar gesto
  exagerado.
- `account_list_force_bottom_scroll_notches`: scroll usado na primeira tentativa
  para chegar ao final da lista.
- `account_list_retry_scroll_notches`: scroll usado nas tentativas seguintes.
- `account_list_scroll_extra_rows`: margem extra usada no calculo de scroll por
  quantidade de contas.
- `account_list_scroll_pulse_notches`: tamanho de cada pulso de wheel.
- `account_list_scroll_pulse_delay_seconds`: pausa entre pulsos de wheel.
- `account_list_scroll_settle_seconds`: tempo para a lista estabilizar antes de
  clicar.
- `account_list_click_attempts`: quantidade maxima de tentativas de abrir o
  formulario.
- `another_account_click_sweep`: lista de pontos testados para o botao "Outra
  Conta"; no fluxo atual fica apenas o ponto calibrado.
- `username`: ponto do campo de usuario.
- `password`: ponto do campo de senha.
- `remember`: ponto do checkbox "lembrar de mim".
- `enter`: ponto do botao de login.

## `input.server_list`

- `first_item`: centro da primeira linha clicavel de servidor visivel.
- `row_height`: distancia vertical entre linhas de servidor.
- `visible_rows`: quantidade de linhas de servidor visiveis.
- `scroll_anchor`: ponto usado para hover/wheel na lista de servidores.
- `scroll_notches_per_row`: quantidade de wheel por linha de servidor.
- `scroll_pulse_notches`: tamanho de cada pulso de wheel.
- `scroll_pulse_delay_seconds`: pausa entre pulsos.
- `scroll_settle_seconds`: pausa apos scroll antes de clicar.
- `confirm_with_enter`: pressiona `Enter` depois de clicar no servidor.

## `input.character_list`

- `slot_points`: pontos calibrados por slot de personagem. A chave e o slot lido
  da memoria; o valor e o centro do card clicavel na lista da direita.
- `first_item`: centro do primeiro card de personagem na lista da direita.
- `row_height`: distancia vertical entre cards de personagem.
- `visible_rows`, `scroll_anchor`, `scroll_pulse_notches`, `scroll_pulse_delay_seconds`,
  `scroll_settle_seconds`: quando o personagem-alvo esta **abaixo da dobra**
  (`index >= visible_rows`), o agente rola a lista de personagens ate o fim (o
  ScrollRect clampa) e mira **contando de baixo** — igual a lista de servidores.
  Ajuste `visible_rows`/`scroll_anchor`/`row_height` se o clique pos-rolagem ficar
  levemente fora.
- `entry_button`: ponto antigo do botao de entrada, mantido apenas como fallback
  opcional.
- `select_delay_seconds`: pausa entre selecionar o card e confirmar entrada.
- `entry_delay_seconds`: pausa antes do segundo clique no mesmo card.
- `entry_wait_after_action_seconds`: tempo curto para verificar se o jogo entrou
  apos cada acao.
- `entry_use_button_fallback`: permite tentar o `entry_button` se o segundo
  clique falhar.
- `entry_try_enter_fallback`: permite tentar `Enter` se os cliques falharem.
- `entry_try_extra_slot_click_fallback`: permite um clique extra no mesmo card
  antes de aguardar o timeout completo.
- `double_click_gap_seconds`: intervalo usado antes do clique extra.
- `confirm_with_enter`: quando `true`, usa `Enter` como confirmacao principal;
  no fluxo atual deve ficar `false` porque o correto e clicar duas vezes no
  mesmo card.

## `timeouts`

- `process_start_seconds`: tempo maximo para iniciar/localizar processo.
- `window_seconds`: tempo maximo para encontrar a janela principal.
- `gameassembly_seconds`: tempo maximo para `GameAssembly.dll` carregar.
- `mloginui_seconds`: tempo maximo para encontrar `MLoginUI.Instance`.
- `loading_seen_seconds`: tempo maximo para observar tela de loading inicial.
- `login_screen_seconds`: tempo maximo para tela de login ficar utilizavel.
- `login_form_seconds`: tempo maximo para formulario de login aparecer.
- `server_list_seconds`: tempo maximo para lista de servidores aparecer.
- `lobby_seconds`: tempo maximo para lista de personagens aparecer.
- `game_ui_seconds`: tempo maximo para confirmar entrada no jogo.
- `state_poll_seconds`: intervalo entre leituras de estado.
- `inspect_ready_seconds`: tempo que o modo `inspect` aguarda a memoria ficar
  pronta antes de desistir.

## `debug`

- `debug`: quando `true`, habilita logs mais detalhados para diagnostico.
