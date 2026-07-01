# Agente com monitores desligados

## Rodar em segundo plano (jogar outro jogo) e multi-cliente

No **modo por memória** (`input.memory_ui.enabled`) o agente é "invisível" para o resto do PC:

- **Não rouba foco nem mexe na janela:** no memory_ui o `run()` **não** chama `bring_to_front`
  nem redimensiona a janela do MEGAMU (a UI é acionada por memória, sem pixels/foco). Você pode
  ter outro jogo em foco.
- **Não pausa em segundo plano:** o agente força `Application.runInBackground = true` por
  memória (`ensure_run_in_background`) para a main thread do Unity continuar rodando quando o
  MEGAMU perde o foco — senão o acionamento por memória falharia.
- **Modo de janela do outro jogo:** use **borderless/janela** (suportado e confiável). Em
  **fullscreen exclusivo** o MEGAMU pode estrangular no `present` da GPU (ocluso) e as AÇÕES por
  memória podem atrasar/falhar — a leitura/detecção continua, mas prefira borderless.
- **Multi-cliente seguro:** o agente **abre e é dono do SEU cliente** (`automation.dedicated_client`,
  default on): nunca anexa a um MEGAMU que ele não abriu e **fecha apenas pelo PID do próprio
  cliente** (`taskkill /F /PID`, nunca `/IM`). Assim você pode abrir um MEGAMU à parte para jogar
  manualmente sem o agente lê-lo ou fechá-lo. (O agente identifica o seu cliente pelo pid novo no
  launch e ignora os pré-existentes.) **Pré-requisito a confirmar:** que o MEGAMU permita 2
  instâncias simultâneas (sem lock single-instance). Obs.: o cliente in-world pode rodar elevado/
  protegido (anti-cheat) — o Dashboard roda como admin (`--uac-admin`) para conseguir abri-lo.

O fluxo de login por memória é **humanizado por tempos** (pausas de reação + jitter entre os
passos, via `Humanizer`), mantendo `set_text` instantâneo (digitação char-a-char por memória
custaria N chamadas remotas, arriscado).

---

O agente envia input por duas vias: **SendInput/SetCursorPos** (cursor físico, precisa de
janela em foreground e de um display ativo) e **PostMessage** (mensagens direto à janela do
jogo, usado em parte do fluxo de login). Captura de tela (`visual_fallback.py`) também
depende de um display ativo.

## O que funciona

- **Monitor desligado no botão / na tomada**: o Windows normalmente **mantém o display
  ativo** (a "tela virtual" não muda). Coordenadas, foreground e captura continuam
  válidos — o agente segue funcionando. Este é o cenário recomendado.
- **"Desligar vídeo após X min"** (energia do Windows): em geral seguro (o display segue
  enumerado), mas teste uma vez com o seu hardware — alguns drivers removem o display ao
  suspender o vídeo.

## O que quebra

- **Cabo desconectado / monitor removido pelo sistema**: o display some da tela virtual.
  `SetCursorPos`/`ClientToScreen` passam a devolver coordenadas inválidas, o foreground
  falha e a captura de tela sai preta → o relog falha.
- **Sessão bloqueada (Win+L) ou suspensão do PC**: input global não chega à janela.

## Workarounds

1. **Desligue o monitor pelo botão**, não pelo cabo. Mantenha a sessão desbloqueada.
2. Energia do Windows: desative suspensão do PC; bloqueio de tela desativado (ou use
   ferramenta tipo "Caffeine"/política local para não bloquear).
3. Se precisar remover o monitor físico (ex.: máquina "headless"), use um
   **dummy plug HDMI/DisplayPort** (~R$ 20): o Windows enxerga um display real e tudo
   funciona normalmente.

## Modo sem monitor (por software)

> **⚠️ Modo por mensagens (PostMessage) — NÃO funciona:** teste de 12/06/2026 mostrou que o
> cliente do MEGAMU **ignora mensagens de mouse** (PostMessage E SendMessage, mesmo com foco
> falso) — lê o mouse por Raw Input/polling. Mantenha o toggle `input.headless` DESLIGADO.
>
> **✅ Acionamento por MEMÓRIA (IL2CPP) — funciona (13/06/2026):** o fluxo de login **inteiro**
> roda sem mouse/teclado/monitor, acionando a UI direto na memória pela main thread do jogo.
> Validado ponta a ponta (abrir conta → usuário/senha → Entrar → servidor → personagem →
> dentro do jogo). Detalhes na seção "Acionamento por memória" abaixo. É o caminho oficial
> para rodar sem monitor; está **gated** (`memory.allow_remote_calls`, default OFF) e a
> integração no loop de relog de produção é o próximo passo.
>
> Enquanto a integração não fecha, o caminho de produção continua: input físico (SendInput) +
> display ativo (monitor desligado no botão, ou **dummy plug HDMI**).

O agente tem um **"Modo sem monitor"** (aba Configurações → Automação, ou
`input.headless.enabled` no `config.json`). Com ele ligado:

- **Mouse**: todos os cliques/scrolls/arrastos vão por mensagens direto à janela do jogo
  (`WM_MOUSEMOVE`/`WM_LBUTTONDOWN`/...), sem mover o cursor físico e sem precisar de
  display. A **humanização é preservada**: ponto sorteado dentro do hitbox, trajeto com
  curva/cadência variável (sequência de `WM_MOUSEMOVE`) e tempos de reação/clique
  aleatórios — para o jogo, as mensagens são as mesmas de um mouse real.
- **Teclado**: digitação por `WM_CHAR` e teclas (Enter/Home/Tab) por `WM_KEYDOWN/UP`
  direto no HWND (`input.headless.keyboard_messages`, ligado por padrão). Se o cliente
  ignorar mensagens de teclado (Raw Input), desligue esse subflag para voltar ao
  SendInput — aí um display ativo (dummy plug) volta a ser necessário só para o teclado.
- **Foreground**: não exige mais a janela em primeiro plano (`skip_bring_to_front`);
  apenas restaura se estiver minimizada.
- **Captura de tela**: a detecção visual do botão "Outra Conta" é pulada (usa o cálculo
  por memória/coordenadas, fallback que já existia).
- Confirmações de servidor/personagem passam a usar **Enter** (mais confiável por
  mensagens que duplo-clique).

### Roteiro de validação (faça nesta ordem)

1. **Monitor ligado + modo ligado**: `python run_agent.py run <conta> --headless` e
   observe cada etapa (login digitado, servidor, personagem, helper). O `--headless`
   força o modo só nessa execução.
2. Se a digitação não aparecer: `input.headless.keyboard_messages = false` e repita
   (mouse por mensagens + teclado físico; headless completo exigirá dummy plug).
3. **Monitor desligado no botão**: repita o `run` e confira pelos logs + site.
4. **Display removido** (cabo fora): repita; o log deve mostrar "pulando foreground" e o
   fluxo completar.
5. Loop real: `python run_agent.py agent` com o modo ligado por algumas horas
   (gatilhos de offattack e queda), conferindo Telegram/site.

O diagnóstico de arranque avisa no log se detectar **0 displays com o modo desligado**.

## Acionamento por memória (IL2CPP) — caminho oficial sem monitor

Como o cliente ignora input por mensagens, acionamos a UI **direto na memória**, chamando os
métodos do próprio jogo (`UnityEngine.UI.Button.Press`, `InputField.set_text`, `Toggle.set_isOn`)
e a API IL2CPP (`il2cpp_string_new`). Implementação em `memory_reader.py` (executor) e
`game_state_reader.py` (login/servidor/personagem). Gated por `memory.allow_remote_calls`.

**Executor de main thread** (`MemoryReader.main_thread_call`): métodos de UI Unity só são seguros
na **main thread** (chamar via `CreateRemoteThread` crasha). O executor:
1. Suspende a main thread (a que criou a janela) **em loop** até pegá-la com o RIP **dentro de
   GameAssembly.dll** (= executando código do jogo). A ~60fps ela passa por lá a cada frame.
   Numa tela **ociosa** a thread fica no loop do UnityPlayer/num syscall e nunca entra em
   GameAssembly → o catch expira (`catch_timeout_s`) e falha **limpo** (sem crash). Por isso a
   integração de produção deve agir **durante as transições** (UI ativa), não em telas paradas.
2. Redireciona o RIP para um stub (numa stack própria) que chama `func(rcx, rdx, r8)`, grava o
   retorno e estaciona; o Python então restaura o CONTEXT original inteiro.

**Passos do login por memória** (`game_state_reader`):
- "Outra Conta": `press_button` no `MLoginUI.AccountListAnotherButton`.
- Usuário/senha: `set_input_text` (cria `System.String` e chama `InputField.set_text`).
- **Lembrar de mim**: `ensure_remember_unchecked()` — lê o `Toggle.m_IsOn` e **desmarca** se
  estiver marcado (vem marcado por padrão); idempotente.
- Entrar: `press_button` no `LoginFormEnterButton`.
- **Servidor**: `select_server_by_memory(matcher)` — percorre as linhas instanciadas
  ("Item(Clone)" sob `ServerListPanel`), lê o Label (`UnityEngine.UI.Text`, ex.: "MEGAMU Sv1")
  e dá `Press` na linha que casa. (Lista é virtualizada: ~19 linhas instanciadas; servidores
  além disso exigirão rolagem por memória — pendente.)
- **Personagem**: `select_character_by_memory(slot)` — se o card já está pré-selecionado
  (`MLobbyUI.SelectedIndex == card`) dá **um** `Press` (entra direto); senão dá **dois**
  (selecionar + entrar). **Nunca** chama a main thread após o press de entrada (a transição de
  cena estaria em curso e derrubaria o jogo).

A UI é localizada via traversal por memória (`GameObject.get_transform`, `Transform.GetChild/
get_childCount`, `Object.get_name`) e o Button/Text de cada linha vem de
`Component.GetComponent(Type)` — **usar o RVA EXATO do overload `(Type)`** (o dump colapsa
overloads de mesmo nome; o genérico/`(string)` crasha). Os RVAs ficam em `memory.method_rvas`
(atualizáveis por `scripts/update_rvas.py`).

### Integração no fluxo de relog (flag `input.memory_ui.enabled`)

Ligado o flag (toggle "Modo sem monitor (por memória)" na GUI, ou `--memory-ui` no CLI, ou
`memory.allow_remote_calls`/escrita implícitos), o `LoginAutomation.run()` usa o caminho por
memória em vez do físico, ramificando em:
- `_perform_login` → `_perform_login_memory` (abre form via Button.Press, `login_via_memory`,
  reabre + reenvia uma vez em bounce);
- `_select_server` → `_select_server_memory` (casa a linha pelo Label e dá Press);
- `_select_character` → `select_character_by_memory` (entrada **adaptativa**: pressiona o card e
  verifica se a entrada começou; se não, usa o `CharacterEntryButton`; nunca pressiona durante a
  transição de cena — só lê memória para detectar `GameUI`);
- `_send_chat_commands` → `send_chat_via_memory` (escreve o texto no `ChatFrame.m_InputField` e
  **invoca o `m_OnClick` do `m_Submit`** via `UnityEvent.Invoke`; o `Button.Press` e os eventos
  `onSubmit/onEndEdit` do InputField NÃO enviam — ver bloco de robustez abaixo);
- **HOME (ligar o Helper de farm)** → `start_helper_via_memory` chama `UserHelper.EnableHelper`
  (`Game._Player.Helper`) após o gate de skills, e confirma pelo flag `UserHelper.ENABLED_FLAG`.
  O método tem nome ofuscado (muda a cada build): é re-resolvido por **xref da string estável**
  "Helper is enabled" (ver `memory.method_rva_strings` + `scripts/update_rvas.py`).

O `relog_orchestrator` não precisou mudar: ele faz `copy.deepcopy` da config base por conta
(`_account_config`), então o flag flui para cada relog automaticamente.

**Validado (15/06/2026)**, conta real (siegsl19/piruereto, Sv17), pelo `run()` completo: login →
"MEGAMU Sv17" → personagem (card + CharacterEntryButton) → **dentro do jogo** (`core_ready`) →
ligar Helper → `/offattack` por memória → **"cliente voltou para a tela de contas"** (off-attack
aceito) — tudo sem mouse/teclado/monitor, sem crash, `rc=0`. Seleção de servidor ~3–6 s
(era ~185 s).

> **Histórico (14/06 → 15/06):** no teste de 14/06 o `/offattack` não chegava a ser enviado, o
> que aparecia como falso "safezone". Investigado ao vivo: o `m_Submit.Press` aborta em
> `!IsInteractable()` (o botão fica desabilitado com o chat recolhido) e o `ChatFrame` **não**
> escuta `InputField.onSubmit/onEndEdit` (lê o Return no `Update()`). O que envia de verdade é
> **invocar o `m_OnClick` do `m_Submit`** direto (`UnityEvent.Invoke`) — comprovado: limpa o
> `m_Text` e o `/offattack` derruba o cliente para a tela de contas.

**Sobre a rolagem de servidor:** não é necessária. A lista instancia exatamente os servidores
**visíveis** (Sv1–Sv18 + Hunting = 19 linhas); os não-jogáveis (Staff/Siege/Market/Event/Speed)
vêm `visible=False` e não entram na UI. Todos os servidores selecionáveis já têm linha
instanciada. (Se um build futuro tiver mais servidores visíveis que o pool, aí sim precisaria de
rolagem — set `ScrollRect.verticalNormalizedPosition` por memória + re-scan.)

### Resolução de métodos ofuscados por xref de string

Métodos com nome ofuscado (mudam a cada build, ex.: o de ligar o Helper) NÃO podem ser
resolvidos por nome no `update_rvas.py`. Em vez disso, `memory.method_rva_strings` mapeia um
alias estável → uma string literal estável que o método referencia (ex.:
`"UserHelper.EnableHelper" → "Helper is enabled"`). O `update_rvas.py` acha a string no dump
(`ScriptString`), escaneia a seção de código (`il2cpp`) por uma referência RIP-relative a ela
(filtrando por opcode e pela classe do alias) e grava o RVA do método. Assim o recurso
sobrevive a updates do jogo sem depender do nome ofuscado.

**Status:** o fluxo headless por memória está completo — login, servidor, personagem, ligar o
Helper de farm e `/offattack`, todos por memória, sem mouse/teclado/monitor.

### Desempenho e robustez (correções pós-teste)

- **Seleção de servidor rápida:** antes percorria a árvore de UI com centenas de
  `main_thread_call` (lento nas telas ociosas: ~185s, e o watchdog matava o relog).
  Agora os filhos do Transform são lidos por **memória pura** (`_calibrate_tf_layout` +
  `_raw_children`, auto-calibrado e VERIFICADO contra `GetChild`; cai no caminho por
  método se não bater), e a linha-alvo é pressionada pelo **rank visível** com
  confirmação do Label. O watchdog ganha folga no memory_ui
  (`automation.stuck_timeout_memory_ui_seconds`). Os offsets do layout do Transform são
  **constantes do build** (iguais em todo processo), então a calibração (≈4
  `main_thread_call`) é cacheada no **nível da classe** (`_TF_LAYOUT_CACHE`) e só roda
  uma vez por execução do agente — os relogs seguintes já partem do caminho rápido.
- **`main_thread_call` sob carga de MUITOS clientes (contenção de GPU):** a travessia
  rápida cortou o NÚMERO de chamadas, mas cada `main_thread_call` ainda depende de capturar
  a main thread dentro de `GameAssembly`. Diagnóstico do erro de timeout mostrou a thread
  **96% em `ntdll`** (`[amostras=975; ntdll:935, UnityPlayer:30, win32u:9]`) e o relógio de
  estado CONGELADO — o **player loop parou**. Causa: com vários clientes renderizando a
  ~300 FPS o **GPU satura**; o present/swap de um cliente em **2º plano BLOQUEIA** (a main
  thread fica presa no present, em ntdll) e o loop congela. Medições que sustentam isso: 1
  cliente sozinho (mesmo minimizado/ocluso/pequeno) NUNCA congela (<1s); saturar só CPU
  (34 processos) NÃO reproduz; saturar GPU (FurMark) deixa ~0.1–3s (lento, não congela);
  ou seja é contenção de GPU entre **múltiplos** clientes (não reproduzível com 1).
  Mitigações: (1) **prioridade da thread** elevada no hijack (`SetThreadPriority` HIGHEST,
  exige `THREAD_SET_INFORMATION` no OpenThread); (2) `catch_timeout_s` 8s→15s; (3) cache de
  calibração; (4) **janela menor** (abaixo) = menos GPU por frame, seguro. **Diagnóstico**
  mantido no erro de timeout.
- **Crash "fecha do nada" = restore-mid-método (CORRIGIDO 16/06):** com 1 cliente num PC
  forte (sem contenção), o log instrumentado mostrou `mtcall[chat m_Submit.onClick] STUB NÃO
  SINALIZOU em 5.0s` — o método injetado não retornava no prazo e o agente RESTAURAVA o
  contexto (`SetThreadContext`) com o método em andamento, jogando o RIP de volta no meio de
  código do jogo (locks/stack em uso) → **corrompia e derrubava o cliente**. O crash era o
  próprio agente. Correção em `main_thread_call`: `timeout_ms` 5s→20s (handler lento termina
  e o restore vira seguro) e, **se ainda não retornar, NÃO restaurar** — aborta o relog sem
  mexer no contexto (vaza as páginas remotas; o orquestrador reinicia o cliente). O restore
  só acontece quando o stub sinaliza (thread parada no `jmp $` = seguro). O `onClick` do chat
  às vezes demora/não retorna; se o problema persistir, testar com só `/offattack` habilitado.
  > **Cap de FPS — DESCARTADO (causa crash):** existe `automation.memory_ui_target_fps`
  > (default **0** = desligado), mas capar o FPS (ex.: 30) DESESTABILIZA o `main_thread_call`
  > e o jogo **trava/crasha** (principalmente ao entrar no personagem): com o loop dormindo
  > entre frames a thread é capturada em janelas piores e o redirect fica inseguro; a janela
  > do jogo chega a sumir. Em produção, os erros eram `SuspendThread error 5`,
  > `stub não sinalizou` e `ReadProcessMemory error 299` (processo morrendo). NÃO usar; para
  > aliviar GPU, prefira a janela menor.
- **Janela menor no modo memória (economia de GPU — lever SEGURO):** como a UI é acionada
  por memória (sem pixels), a janela pode abrir bem menor (menos GPU por frame, ajuda na
  contenção, sem mexer no loop/hijack).
  `game.memory_ui_resize_window` (default ligado) + `game.memory_ui_window_width/height`
  (default 800x600) redimensionam SÓ no memory_ui, **separado** do `game.window_width/height`
  (modo por clique). `resize_client` é `SWP_NOACTIVATE` → não rouba o foco mesmo em 2º
  plano; reaplicado após o login porque o Unity re-impõe a resolução salva ao abrir.
  Configurável na GUI (Configurações → Automação). Testado: NÃO causa o congelamento
  (1 cliente pequeno+ocluso roda normal); o congelamento é a contenção de GPU acima.
- **Chat enviado invocando o `m_OnClick` do `m_Submit`:** `send_chat_via_memory` escreve o
  texto no `m_InputField` (`set_text`) e chama `UnityEvent.Invoke` no `m_Submit.m_OnClick`
  (offset `Button.m_OnClick` = 0x100). Comprovado ao vivo (limpa o `m_Text`; `/offattack`
  derruba o cliente p/ a tela de contas). **Não** funcionam, e por quê:
  - `Button.Press()` aborta cedo em `!IsActive()/!IsInteractable()` — o `m_Submit` fica
    desabilitado com o chat recolhido, então o Press não faz nada;
  - `InputField.SendOnSubmit/SendOnEndEdit` (eventos do Enter) não enviam: o `ChatFrame`
    não assina esses eventos (lê o Return no próprio `Update()`), o `m_Text` nem limpa.
    Era a causa do falso "safezone".
- **Sem clique físico no memory_ui:** se o press por memória da "Outra Conta" falhar, o
  agente re-tenta por memória e **não** cai para clique físico (que não funciona sem
  foco/monitor) — em último caso aborta e o orquestrador reabre o cliente.
