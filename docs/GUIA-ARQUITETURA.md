# Guia de Arquitetura — Dashboard

Guia central para entender o projeto rápido. Três partes num mono-repo:
**backend** (API + painel), **frontend** (painel web) e **agente local** (bot de relog
que roda na máquina do dono, lendo a memória do jogo).

---

## 1. Visão geral

```
  ┌────────────┐     HTTPS (apelido+código / JWT)      ┌──────────────────────┐
  │  Frontend  │ ───────────────────────────────────► │       Backend        │
  │ (React/SPA)│ ◄─── SSE /dashboard/live/stream ───── │  (FastAPI + SQLite/  │
  └────────────┘                                       │   PostgreSQL)        │
                                                        └───────┬──────────────┘
  ┌────────────────────────┐   /agent/* (JWT)                  │  lê dados ao vivo
  │   Agente local (Win)   │ ─────────────────────────────────►│  de dashboard.megamu.net
  │  lê memória IL2CPP +   │ ◄── offattacks vencidos / live ───┘
  │  reloga personagens    │
  └────────────────────────┘
```

- **Backend** — API REST + serve o frontend compilado; guarda contas/personagens, calcula o
  painel ao vivo (consultando o dashboard externo `dashboard.megamu.net`), e coordena o agente
  (quais contas relogar, motivo do offline, avisos no Telegram).
- **Frontend** — painel web (dashboard ao vivo, cadastro de contas/personagens, baús, eventos,
  boss log, configurações, admin).
- **Agente local** — roda no PC do dono (Windows). Lê a memória do jogo (IL2CPP) para automatizar
  o login e o relog das contas, sincroniza as contas do `config.ini` do launcher e segue os
  gatilhos que o backend indica.

**Auth**: login por **apelido + código** (não e-mail/senha). O backend emite JWT
(access/refresh/sse). Frontend e agente usam o mesmo contrato.

---

## 2. Como rodar

- **Dev (backend + frontend, hot reload):** `./dev-app.ps1 start` (Windows). Backend em
  `127.0.0.1:8000`, frontend em `127.0.0.1:5173` (proxy do Vite encaminha as rotas para o backend).
- **Produção / Docker / Railway:** `Dockerfile` multi-stage (Node builda o frontend → Python serve
  `dist/` + API na porta 8000). `backend/start.sh` roda `alembic upgrade head` e sobe o uvicorn.
- **Agente local:** `python -m src.relogbot agent` (dentro de `agent/`), ou a GUI via
  `Iniciar_RelogBot.bat`. Empacotar exe: `agent/build-gui.bat` → `dist/Dashboard.exe`.

---

## 3. Backend (`backend/app`)

Fluxo de um request: **rota** (`api/routes`) → valida com **schema** (Pydantic) → chama
**service** (regra de negócio) → **model** (SQLAlchemy) → DB. Auth via dependências em `core/deps`.

### `core/`
- `config.py` — variáveis de ambiente (DATABASE_URL, SECRET_KEY, DATA_ENCRYPTION_KEY, flags do
  poller/dashboard, OWNER_* para criar o admin no boot). Valida config forte em produção.
- `database.py` — engine + `SessionLocal` + `Base`; `get_db()` (dependência). SQLite com
  `PRAGMA foreign_keys=ON`.
- `security.py` — JWT (HS256): tokens `access` (~60min), `refresh` (~30d), `sse` (~60s); hash de
  código com bcrypt.
- `deps.py` — `get_current_identity` (valida Bearer), `get_current_user`, sessão efêmera para SSE,
  `require_admin`.
- `crypto.py` / `account_secrets.py` — cifra os segredos de conta (senha/keys) com Fernet, escopo
  por usuário (prefixo `enc:v1:`).
- `rate_limit.py` — limite por (ação, IP) em memória (login 10/15min etc.).

### `models/`
Principais: `User` (apelido+código, is_admin), `Account` (login, segredos cifrados, VIP,
`relog_blocked`), `Character` (nome, classe, resets, status_geral, santa_group),
`OffAttackSession` (sessão de farm 12h: active/expired/replaced), `AgentStatus` /
`AgentLiveSnapshot` (telemetria do agente), `CharacterStatusTransition` (histórico online/offline,
base para detectar morte/relog), `Setting` (chave-valor por usuário: Telegram), `RefreshSession`,
`Category`/`CharacterCategoryConfig`, `StorageProfile`, `Alert`.

### `services/`
- `dashboard_service.py` — **coração do painel**: monta as rows ao vivo (snapshot do agente OU
  consulta ao `dashboard.megamu.net`), faz cache, **classifica o offline** (morte via
  `last_death_at`; VIP via `vip_expira_em` → bloqueia relog) e **dispara Telegram**
  (`_dispatch_telegram_notifications`).
- `offattack_service.py` — inicia/encerra sessões e marca **expirado** após 12h
  (`duration_hours`).
- `telegram_service.py` — `send_telegram(token, chat_id, texto)` (config por usuário em `Setting`).
- `auth_service.py` — `login(name, code)`, `refresh`, `logout`.
- `accounts_service.py` / `account_secrets.py` — CRUD de contas + cifra/decifra; limpa
  `relog_blocked` ao reconfigurar VIP.
- `live_poller.py` / `background_live_poller.py` — fila por usuário para o SSE e poller de fundo
  (atualiza todos periodicamente, dispara Telegram mesmo sem painel aberto).
- Outros CRUD: `characters_service`, `character_registry_service`, `categories_service`,
  `storage_profiles_service`, `settings_service`, `events_service`,
  `character_status_transition_service`.

### `api/routes/` (prefixo → o que faz)
- `/auth` — login/refresh/logout/me/sse-token.
- `/dashboard` — `/summary`, `/live`, `/live/stream` (SSE).
- `/agent` — **integração do agente**: `/sync` (telemetria), `/config` (sobe contas do
  config.ini), `/ping` (heartbeat), `/offattack/expired` (gatilho 1 — contas a relogar, exclui
  `relog_blocked`), `/relog/confirm` (sucesso reinicia o offattack), `/account/event`
  (no_vip/already_logged/login_failed → Telegram + bloqueio).
- `/accounts`, `/characters`, `/categories`, `/character-category-config`,
  `/character-registry`, `/character-transitions`, `/offattack`, `/settings`,
  `/storage-profiles`, `/events`, `/boss-log`, `/admin`.

### Banco / migrações
Alembic em `backend/migrations/versions/` (head atual: `f9e8d7c6b5a4`). `start.sh` roda
`alembic upgrade head` no deploy. Em dev (SQLite) rode o mesmo comando dentro de `backend/`.

---

## 4. Frontend (`frontend/src`)

- **Entry/rotas:** `main.tsx` → `App.tsx` (react-router). `/login` público; resto protegido por
  `ProtectedRoute` dentro do `AppShell`.
- **`pages/`:** `DashboardPage` (ao vivo via SSE, agrupa por status, countdown de offattack),
  `LoginPage` (apelido+código), `CharactersPage` (cadastro login+personagem), `StoragePage`
  (baús), `CategoriesPage`, `EventsPage`, `BossLogPage`, `SettingsPage` (Telegram, farm types),
  `AdminPage` (usuários).
- **`components/`:** `AppShell` (layout + drawer), `SidebarMain` (navegação), `DataTable`,
  `DetailDrawer`, `MetricCard`, `PageHeader`/`PageHeading`, `Panel`, `StatusBadge`, `EmptyState`,
  `ProtectedRoute`.
- **`contexts/` + `hooks/`:** `AuthContext` (restaura sessão via refresh token, login/logout,
  ouve `auth:unauthorized`), `useAuth`, `useAppShell`, `useFarmTypes`.
- **`lib/api.ts`:** cliente HTTP. Access token em memória, refresh token em `localStorage`,
  **auto-refresh em 401**, e todos os endpoints REST. `lib/mock-data.ts` = só `navigationGroups`.
- **`types/`:** `api.ts` (tipos do backend) e `ui.ts` (tipos de UI).
- **Comandos:** `npm run dev` (Vite), `npm run build` (`tsc -b` + vite), `npm run lint`.
- **Live:** `DashboardPage` abre `EventSource` em `/dashboard/live/stream?token=<sse>`; fallback
  por polling a cada 10s.

---

## 5. Agente local (`agent/src/relogbot`)

Bot Windows que lê a **memória IL2CPP** do jogo para automatizar login/relog. Não forja
token/sessão — usa o fluxo normal da UI (input virtual) e a memória só para decidir/validar.

### Módulos (o que cada um faz)
- `memory_reader.py` — WinAPI: OpenProcess/ReadProcessMemory, enumeração de módulos (retry em
  ERROR_BAD_LENGTH), leitura de int/ptr/bool/string IL2CPP.
- `offsets.py` — **offsets/RVAs do build atual** (calibração; muda a cada update do jogo).
- `game_state_reader.py` — decodifica memória: `MLoginUI`/`Game` instance, estado de login, listas
  de servidor/personagem, validação de HUD, estado de conexão, texto de UI.
- `process_launcher.py` — acha/inicia o jogo e espera `GameAssembly.dll`.
- `window_controller.py` — acha a janela, **traz pra frente (AttachThreadInput)**, redimensiona
  1280×720, converte coordenadas.
- `input_controller.py` — SendInput (teclado/mouse/wheel/texto).
- `visual_fallback.py` — detecção por imagem (achar o botão "Outra conta" após rolar).
- `login_automation.py` — **fluxo de 1 conta como máquina de estado**: processo → memória → login
  → servidor → personagem → Helper → comandos de chat. Classifica o resultado em
  `result_reason` (ok / no_vip / already_logged / server_full_timeout / connection / error).
- `relog_orchestrator.py` — **o cérebro do modo `agent`**: autentica, sincroniza contas do
  config.ini + ping, e dispara os relogs pelos gatilhos; reporta eventos ao backend.
- `api_client.py` — cliente HTTP (urllib): login(name,code), refresh, ping, push_config,
  get_expired_offattacks, get_live, confirm_relog, report_account_event.
- `megamu_config.py` — acha/le o `config.ini` (JSON) do launcher → `{login: {key, key_m}}`.
- `credentials.py` / `secure_store.py` / `paths.py` — store local de senhas + refresh token
  (DPAPI no Windows) em `%LOCALAPPDATA%\Dashboard`.
- `config_manager.py` — carrega `config.json` mesclado com `DEFAULT_CONFIG`.
- `gui.py` — GUI tkinter (Conexão & Jogo, Senhas, Desenvolvedor/calibração, Logs).
- `logger.py` — logs em console + arquivo. `__main__.py` — comandos `run|inspect|agent|creds`.

### Gatilhos de relog (modo `agent`)
1. **Offattack vencido** (12h): `GET /agent/offattack/expired`.
2. **Caiu offline antes das 12h** (o jogo desconectou) **sem morte e sem VIP**: derivado de
   `GET /dashboard/live` (offline em N leituras + `last_death_at` inalterado + não `relog_blocked`).

Não reloga: **morte** (avisa no Telegram) e **VIP expirado** (avisa + bloqueia até reconfigurar
no site). Casos no login: **servidor cheio/conexão** → re-tenta por tempo
(`server_entry_budget_seconds`); **sem VIP** (servidores 14-18 indisponíveis) → pula + avisa;
**conta já logada** (sessão em outro dispositivo) → pula + avisa.

### `config.json`
Blocos: `backend` (api_url, apelido/código, config.ini, offline_relog), `game` (executável),
`account` (preenchido pelo orquestrador no modo agent), `selection`, `automation` (Helper +
`chat_commands` + tempos + VIP), `memory`/`input`/`timeouts` (**calibração**). Cada campo está
documentado em `agent/config.reference.jsonc` e `agent/docs/config-reference.md`.

> **Calibração (offsets/coordenadas)** depende do build do MEGAMU. Para regerar, use o
> Il2CppDumper no `GameAssembly.dll` atual e atualize `memory.type_info_rvas`/`method_rvas` +
> `offsets.py`. Veja `agent/docs/implementation-guide.md`.

---

## 6. Onde mexer para tarefas comuns

- **Novo endpoint:** crie/edite o router em `backend/app/api/routes/`, registre em
  `app/main.py` (`app.include_router`), adicione schema em `app/schemas/` e regra em
  `app/services/`.
- **Novo campo no dashboard:** model (`models/`) → migração Alembic → `DashboardLiveRow`
  (`schemas/dashboard.py`) → preencher em `dashboard_service` → consumir no frontend
  (`types/api.ts` + `DashboardPage`).
- **Novo comando de chat do agente:** `automation.chat_commands` (config) + aba "Conexão & Jogo"
  da GUI; a execução já é genérica em `login_automation._send_chat_commands`.
- **Recalibrar o agente após update do jogo:** regerar offsets (Il2CppDumper) e ajustar
  `offsets.py`/`config` (ver seção 5). Os **RVAs** agora são **servidos pelo backend**
  (`GET /agent/runtime-config`, tabela `global_settings` chave `agent_memory_rvas`, editável por
  `PUT /admin/agent-rvas`): publique-os de uma máquina que funciona, sem reembarcar o `.exe`
  (ver [agent/docs/atualizar-rvas.md](../agent/docs/atualizar-rvas.md)).
- **Ligar Telegram:** em Configurações no painel (chaves `telegram_*` no `Setting`).

---

## 7. Pendências / limites conhecidos

- **Detecção de morte dedicada no backend** ainda é heurística (`last_death_at` recente). Plano:
  `docs/plano-deteccao-morte.md`.
- **Leitura de texto de diálogo** do jogo é best-effort; `AlreadyLoggedError` em
  `login_automation.py` é um hook tratado mas ainda não disparado (o backend cobre o caso "já
  logada" por ver a conta online).
- **Relog é serial** (1 jogo por vez): o agente fecha/reabre o jogo entre contas.
- O agente é **Windows-only** (WinAPI/DPAPI/leitura de memória).
