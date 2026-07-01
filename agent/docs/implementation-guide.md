# Guia de Implementacao

## Principio

A ferramenta fica fora do jogo. Ela usa `ReadProcessMemory` para ler estado e validar progresso, e usa `SendInput` para fazer os eventos normais da interface.

Ela evita escrever ponteiros gerenciados IL2CPP e nao escreve credenciais, token, `SessionId`, `ServerCode` ou personagem atual em memoria.

## Atualizar RVAs apos um update do jogo

Quando o MEGAMU atualiza, o `GameAssembly.dll` e recompilado e os RVAs mudam — o
agente trava em "Waiting for MLoginUI.Instance..." com TypeInfo* vindo lixo. Para
corrigir, rode (com o jogo instalado):

```bash
python scripts/update_rvas.py
```

Ele localiza o `GameAssembly.dll`/`global-metadata.dat` e o `Il2CppDumper.exe`, gera
um dump novo e grava os RVAs em `config.json` + `DEFAULT_CONFIG` (config_manager.py).
**So os RVAs** sao atualizados; se os *offsets de campo* (`offsets.py`) tambem
mudarem (o agente passa do login mas le campos errados), compare o `dump.cs` novo e
ajuste `offsets.py` a mao.

## Resolucao IL2CPP

Os enderecos do Il2CppDumper sao tratados como RVA:

- `runtime = base(GameAssembly.dll) + RVA`
- `Mega.MLoginUI_TypeInfo = base + 0x04F5B070`
- `Mega.Game_TypeInfo = base + 0x04F8C690`

O leitor faz:

1. Le o ponteiro global `TypeInfo`.
2. Le `Il2CppClass.static_fields` em `class + 0xB8`.
3. Le o campo estatico desejado dentro de `static_fields`.

Para `MLoginUI.Instance`, o offset estatico e `0x0`.
Para `Game.Instance`, o offset estatico tambem e `0x0`.

## Offsets usados

`LoginUI`:

- `CurrentState`: `instance + 0x24`
- `LoginRemember`: `instance + 0x40`
- `ServerListActiveCount`: `instance + 0x4C`

`Game` como hub:

- `_ServerList`: `game + 0x108`
- `UserAccount`: `game + 0x110`
- `_GameUI`: `game + 0x1E0`
- `_LobbyUI`: `game + 0x1E8`
- `_LoginUI`: `game + 0x1F0`

`ServerList`:

- `List`: `server_list + 0x20`

`UserAccount`:

- `Info`: `user_account + 0x20`
- `CurrentCharacter`: `user_account + 0x40`

`UserAccount.AccountInfo`:

- `Characters`: `account_info + 0x30`

`GameUI` validacao inicial:

- `ChatFrame`: `game_ui + 0x50`
- `LocationFrame`: `game_ui + 0x80`
- `HelperWindow`: `game_ui + 0x180`
- `ChatFrame.enabled`: `chat_frame + 0x1A8`

## Fluxo implementado

1. Abre ou localiza o processo.
2. Aguarda janela principal visivel.
3. Aguarda o processo carregar `GameAssembly.dll`; isso evita anexar cedo demais no launcher/updater.
4. Localiza `MLoginUI.Instance`.
5. Le `LoginUI.CurrentState`.
6. Aguarda `Loading` e depois tela de login utilizavel (`Login`, `LoginForm` ou `AccountList`).
7. Se estiver em `AccountList`, clica em "adicionar outra conta".
8. Preenche usuario/senha por teclado virtual.
9. Confirma o login por botao/Enter.
10. Aguarda `ServerList`.
11. Le `ServerList.List` e seleciona por nome/codigo/indice.
12. Aguarda personagens em `UserAccount.Info.Characters`.
13. Seleciona personagem por nome/slot/indice.
14. Aguarda `GameUI` pronto.
15. Pressiona `HOME` e opcionalmente envia `/offattack`.

## Pontos que provavelmente voce vai ajustar

- Coordenadas em `config.json` conforme a UI real.
- `game.resize_window`, `game.window_width` e `game.window_height` se o launcher ignorar argumentos `-screen-width/-screen-height`.
- `account.use_memory_button_press` usa `MLoginUI.AccountListAnotherButton` (`MLoginUI + 0xE0`) e chama `UnityEngine.UI.Button.Press` por RVA para abrir o formulario quando o botao nao esta visivel.
- Mapeamento semantico dos campos de `JADEOBNBJDF` para codigo/nome do servidor, caso seu build use outro campo.
- Criterio de disponibilidade do servidor. A versao inicial considera os flags lidos e ignora entradas nulas.
- Integracao futura de API para preencher `selection.server` e `selection.character` antes do fluxo.
