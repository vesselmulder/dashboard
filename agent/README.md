# Dashboard Agent (RelogBot)

Agente Windows do Dashboard. Reloga contas automaticamente lendo a **memória
IL2CPP** do jogo (sem OCR) e usando input virtual para acionar a UI real do jogo.
Substitui o agente antigo baseado em OCR. Não forja `Token`, `SessionId`,
`ServerCode` nem personagem atual.

## Modo agente (uso principal)

O comando `agent` liga ao backend do Dashboard, sincroniza as contas do
`config.ini` do launcher e reloga os offattacks vencidos.

1. Copie `config.example.json` para `config.json` e preencha o bloco `backend`
   (`api_url`, `name`, `code`) e o `game.executable_path`. Cada campo do config.json
   esta descrito em [config.reference.jsonc](config.reference.jsonc) (referencia
   comentada) e em [docs/config-reference.md](docs/config-reference.md).
2. Cadastre a senha local de cada conta (o backend não expõe senhas):

   ```powershell
   python -m src.relogbot creds add <login>
   python -m src.relogbot creds list
   ```

3. Suba o agente:

   ```powershell
   python -m src.relogbot --config .\config.json agent
   ```

Após o primeiro login o agente guarda um refresh token cifrado por DPAPI em
`%LOCALAPPDATA%\Dashboard`; o `code` pode ser removido do `config.json`.

Para gerar o executável: `build-gui.bat` (produz `dist\Dashboard.exe`, app de janela
que abre na tela de login; despacha os subcomandos CLI internamente).

## Modo de 1 conta (dev / calibração)

Com interface:

```powershell
.\Iniciar_RelogBot.bat
```

Ou direto pelo PowerShell:

```powershell
.\scripts\start_gui.ps1
```

Na interface, escolha o executavel do jogo, preencha usuario/senha, salve e use primeiro `Inspecionar`. Depois use `Iniciar login`.

Se o executavel abrir primeiro um launcher/updater, a ferramenta agora espera o `GameAssembly.dll` aparecer antes de ler memoria. Se o launcher abrir outro `.exe`, preencha `Nome do processo` com o processo real do jogo.

Modo terminal:

1. Copie `config.example.json` para `config.json`.
2. Ajuste `game.executable_path`, `account.username`, `account.password` e as preferências de servidor/personagem.
3. Rode:

```powershell
python -m src.relogbot --config .\config.json run
```

Para apenas anexar ao processo e inspecionar estado/listas:

```powershell
python -m src.relogbot --config .\config.json inspect
```

## Módulos

- `ProcessLauncher`: abre ou localiza o processo do jogo.
- `WindowController`: encontra a janela principal, traz para frente e traduz coordenadas do cliente.
- `MemoryReader`: encapsula `OpenProcess`, `ReadProcessMemory` e leitura de módulos.
- `GameStateReader`: lê `MLoginUI.Instance`, `Game.Instance`, estado de login, servidores, personagens e validação de HUD.
- `InputController`: envia teclado, mouse e texto por `SendInput`.
- `LoginAutomation`: orquestra o fluxo completo.
- `ConfigManager`: carrega configuração externa e faz merge com defaults.
- `Logger`: logs em console e arquivo.

Veja [docs/implementation-guide.md](docs/implementation-guide.md) para detalhes de offsets e próximos pontos de adaptação.

Quando o MEGAMU atualiza, os RVAs IL2CPP mudam e o agente trava em "Waiting for MLoginUI.Instance…". Os RVAs agora são **servidos pelo backend** (o agente busca ao iniciar e sobrepõe o `DEFAULT_CONFIG`). Para publicar os RVAs corretos, veja [docs/atualizar-rvas.md](docs/atualizar-rvas.md) (botão "Enviar RVAs deste PC" na GUI ou `python run_agent.py push-rvas`).

Veja tambem [docs/config-reference.md](docs/config-reference.md) para entender o papel de cada campo do `config.json`.
