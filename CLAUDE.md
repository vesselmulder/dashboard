# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## O que é

Dashboard (antes "MEGAMU Manager"): ferramenta de gestão de contas/personagens do servidor MEGAMU. É **multi-tenant e
fechado por autenticação** (não há auto-cadastro). Três camadas, num **mono-repo** (um único deploy):

- **`backend/`** — FastAPI + SQLAlchemy + Alembic. Serve a API e, em produção, também o frontend compilado.
- **`frontend/`** — React 19 + TypeScript + Vite. Só fala com o backend via `src/lib/api.ts`.
- **`agent/`** — Bot desktop Windows (Python, customtkinter). Lê a **memória IL2CPP** do jogo para automatizar
  login/relog das contas (autentica no backend por apelido+código), sincroniza as contas do `config.ini`
  e segue os gatilhos do backend (offattack vencido / queda offline sem morte/VIP). **Programa separado**,
  não importado pelo backend. Código em `agent/src/relogbot/`.

📖 **Guia detalhado de arquitetura** (backend, frontend, agente + "onde mexer para tarefas comuns"):
[docs/GUIA-ARQUITETURA.md](docs/GUIA-ARQUITETURA.md).

## Comandos

### Backend (de `backend/`)
```bash
python -m venv .venv
.venv\Scripts\activate            # Windows;  source .venv/bin/activate no *nix
pip install -r requirements.txt
alembic upgrade head              # aplica migrations (o schema NÃO é auto-criado)
uvicorn app.main:app --reload
```
- Banco local: SQLite por padrão (sem `DATABASE_URL`). Produção: PostgreSQL.
- Há um `requirements_local.txt` mais leve para rodar local com SQLite.
- Nova migration: `alembic revision --autogenerate -m "descricao"` → revisar o arquivo gerado → commit.

### Frontend (de `frontend/`)
```bash
npm install
npm run dev -- --host 127.0.0.1   # dev (porta 5173)
npm run build                     # tsc -b + vite build (gera frontend/dist, servido pelo backend)
npm run lint
```

### App local / dev (da raiz)
```powershell
.\dev-app.ps1 start   # hot reload backend (8000) + frontend (5173)
.\dev-app.ps1 stop
.\start-local-app.bat # build + sobe a API servindo o frontend (produção local)
```

### Agente (de `agent/`)
```bash
python run_agent.py agent          # loop principal de relog
python run_agent.py creds list     # listar credenciais salvas localmente
python run_agent.py creds add      # adicionar credencial
python run_agent.py run <conta>    # testar login de uma conta
python run_agent.py inspect        # dump de estado (só leitura)
build-gui.bat                      # gera dist/Dashboard.exe (GUI, o que o usuário baixa)
```
Subcomandos de R&D/operação (todos em `src/relogbot/__main__.py`): `getpos` (mapa+x,y do cliente vivo),
`getzen` (calibra o offset do ZEN — só leitura), `moveto <x> <y>` (anda até a coordenada por memória),
`cmdmove <token>` (testa troca de mapa `/move`), `partytest [<nick>]` (R&D de convite de party por
memória), `push-rvas` (publica os RVAs IL2CPP locais no backend — admin; ver `scripts/push_rvas.py`).

### Testes
**Não há testes automatizados** no projeto (nenhum pytest, Jest ou Vitest configurado). Verificação é manual.

## Autenticação (login por código)

**Não há auto-cadastro.** Cada pessoa entra com **apelido + código**; o código é **gerado pelo dono** (admin).

- `models/user.py`: `User.login_name` (apelido, único) + `hashed_password` (hash do **código**). `email` é
  legado/opcional. (A coluna `supabase_user_id` foi removida — o projeto **não usa mais Supabase**.)
- `services/auth_service.py`: `login(db, name, code)` busca por `login_name` (case-insensitive) e verifica o
  código; emite access + refresh (refresh sessions revogáveis em `refresh_session`). Timing-safe (dummy hash).
- `api/routes/auth.py`: `POST /auth/login {name, code}`, `/auth/refresh`, `/auth/logout`, `/auth/me`,
  `/auth/sse-token`.
- `core/deps.py`: `get_current_user`/`get_current_identity` (Bearer ou cookie); `require_admin` /
  `require_admin_identity`. SSE usa sessão de DB efêmera (`get_current_user_sse`) — **necessário** para não
  segurar uma conexão do pool durante o stream longo.
- `core/rate_limit.py`: limite em memória por (ação, IP) — login 10×/15 min, refresh 30×/15 min.
- **Admin (Acessos)** — `api/routes/admin.py`, só admin (`require_admin_identity`):
  `GET /admin/users` (lista + contagens), `POST /admin/users {name, is_admin}` (gera e **retorna o código**),
  `POST /admin/users/{id}/code` (regenera), `PATCH /admin/users/{id}/active` (ativar/desativar),
  `DELETE /admin/users/{id}`. Travas: não desativa/apaga a si mesmo nem o último admin ativo.
  Frontend: `pages/AdminPage.tsx`.
- **Bootstrap do dono** (`main.py:_bootstrap_owner`, no `lifespan`): `OWNER_NAME` + `OWNER_LOGIN_CODE`
  criam/atualizam um admin no arranque (idempotente). `OWNER_CLAIM_EMAIL` (temporário) faz esse login
  **assumir** uma conta antiga existente identificada pelo e-mail (sem mover dados).
- Frontend: `contexts/AuthContext.tsx` (token em memória + refresh no `localStorage`, retry 401→refresh em
  `lib/api.ts`), `pages/LoginPage.tsx` (apelido + código).

## Multi-tenancy

Dados são escopados por `user_id`. `services/crud_base.py` tem famílias de métodos plain e `*_owned`
(`get_owned`, `get_multi_owned`, `create_owned`, …). Endpoints de dados do usuário dependem de
`get_current_user` e passam `current_user.id` ao service.

## Segredos das contas (criptografia em repouso)

`services/account_secrets.py` + `core/crypto.py` criptografam `senha`, `email_recuperacao`, `key`, `keym`
por usuário, usando `DATA_ENCRYPTION_KEY`. **Nunca** trocar `DATA_ENCRYPTION_KEY` depois de ter dados (perde
o acesso aos segredos). Não retornar/armazenar em texto puro; usar `decrypt_account_secret`.

## Dashboard ao vivo (SSE) + integração MEGAMU

`services/dashboard_service.py` monta o estado ao vivo por personagem, a partir de **snapshots do agente**
(`AgentLiveSnapshot`) e/ou do **dashboard externo** `dashboard.megamu.net` (`MEGAMU_DASHBOARD_URL`),
decodificando mapas via `MAP_NAMES`. `services/live_poller.py` faz um poller por `user_id` (diff + broadcast)
para o SSE em `routes/dashboard.py`. `background_live_poller` (env `BACKGROUND_LIVE_POLLER_ENABLED`) mantém
status 24/7 + Telegram. Offattack em `services/offattack_service.py` (sessões active/expired).

> **Detecção de morte × queda:** `dashboard_service._track_status_transition` compara `last_death_at`
> (do dashboard/snapshot) com `Character.last_known_death_at` armazenado. Se ficou **mais novo** entre
> leituras → **morte** (Telegram "💀 morreu", não reloga); valor mais antigo reaparecendo (troca de
> servidor/fonte) é ignorado. Se caiu (online 1→0) sem nova morte → **queda** ("⚠️ caiu sem ser morte");
> a queda consequência de uma morte é suprimida por `pending_death_offline` + janela de graça
> (`PENDING_DEATH_GRACE_SECONDS`). No sentido inverso (queda vista ANTES do `lastDeath` novo — a fonte
> atualiza o `lastDeath` com atraso), a queda abre uma **janela de confirmação**
> (`Character.offline_check_since`, `OFFLINE_DEATH_CONFIRM_SECONDS`, default 120 s): nada é notificado
> e o agente não reloga (`row["offline_death_pending"]`) até confirmar — `lastDeath` novo chegou →
> morte; janela venceu → "caiu sem ser morte"; voltou online antes → nenhum aviso. Durante a janela,
> contas com snapshot do agente também consultam o dashboard externo (mescla o `lastDeath` mais novo),
> pois o snapshot pode parar no valor antigo após a desconexão. Compara os timestamps entre si (imune a fuso horário). O estado
> "offline por morte" é persistido nas transições e exposto como `row["offline_death"]` no
> `/dashboard/live` (`offline_due_death`); o agente não reloga esses personagens (sobrevive a restart
> do agente) e `/agent/offattack/expired` também os exclui. O agente espelha a detecção local como
> redundância e só reloga quedas sem morte. Histórico/contexto: `docs/plano-deteccao-morte.md`.

## Frontend — páginas

| Rota | Arquivo | Descrição |
|------|---------|-----------|
| `/login` | `LoginPage.tsx` | Apelido + código |
| `/dashboard` | `DashboardPage.tsx` | Estado ao vivo + SSE (`/` e rotas desconhecidas redirecionam aqui) |
| `/characters` | `CharactersPage.tsx` | Gestão de personagens |
| `/storage` | `StoragePage.tsx` | Baús / armazenamento |
| `/boss-log` | `BossLogPage.tsx` | Registro de bosses |
| `/events` | `EventsPage.tsx` | Eventos do jogo |
| `/categories` | `CategoriesPage.tsx` | Categorias de farm |
| `/settings` | `SettingsPage.tsx` | Configurações do usuário |
| `/download` | `DownloadPage.tsx` | Baixar o agente (Windows); upload do `.exe` só admin |
| `/admin` | `AdminPage.tsx` | Gestão de usuários (só admin) |

## Download do agente

`api/routes/downloads.py`: `GET /downloads/agent` (baixa o `Dashboard.exe`), `GET
/downloads/agent/info` (metadados p/ a página), `POST /downloads/agent` (admin, upload do `.exe`). O
binário vive em `AGENT_DOWNLOAD_DIR` (`core/config.py`) — em produção, **apontar para um Volume
persistente do Railway** (filesystem é efêmero). O dono builda o `.exe` no Windows
(`agent/build-gui.bat`, GUI windowed, `--name Dashboard --icon icon.ico`) e publica pelo site (admin).

## Agente (`agent/`)

Todo o código vive em `agent/src/relogbot/`. Entradas: `agent/run_agent.py` (sem args/`gui` → abre a
GUI; `agent`/`run`/`inspect`/`creds` → CLI em `src/relogbot/__main__.py`).

- Interface **nativa** (customtkinter, dark), `src/relogbot/gui.py`. Loop principal de relog em
  `src/relogbot/relog_orchestrator.py`.
- Relog por **leitura de memória IL2CPP** + input de janela: `src/relogbot/login_automation.py`
  (offsets em `offsets.py`/`memory_reader.py`; RVAs no `config.json`). Quando o jogo atualiza, o dono
  roda `scripts/update_rvas.py` (ou `atualizar-rvas.bat`) e publica com `scripts/push_rvas.py`; os
  agentes instalados recebem os RVAs novos via `GET /agent/runtime-config` (`runtime_config.py`),
  sem rebuildar o `.exe`.
- Sync: lê o `config.ini` do launcher (`src/relogbot/megamu_config.py`) e envia para `POST /agent/config`,
  que **cria/atualiza as contas** do usuário. Endpoints: `/agent/config`, `/agent/sync`, `/agent/ping`,
  `/agent/runtime-config`, `/agent/offattack/expired`, `/agent/relog/confirm`, `/agent/account/event`.
  `/agent/account/event` recebe eventos do agente que viram aviso no Telegram (o `event`:
  `no_vip` | `already_logged` | `login_failed` | `relog_started` | `low_zen`) — o `low_zen` é só aviso
  (o throttle fica no agente), o relog segue normal.
- **Parking / movimento** (antes do `/offattack`): o agente pode mover o personagem para um destino
  curado por memória (auto-move até coordenada) e "estaciona" por **coordenada** — a posição vira a
  verdade do "estacionado", pois variações de mapa (elbeland/2/3) compartilham o `WorldIndex`. `/move`
  entre mapas vai pelo **chat** (não está no `CommandManager`). Ver os memory notes de parking.
- Credenciais locais protegidas por DPAPI (Windows) via `secure_store.py`.
- Rodar com monitores desligados: o **Modo sem monitor por mensagens** (`input.headless.*`) NÃO
  funciona — o cliente ignora input por mensagens (Raw Input). O caminho que **funciona** é o
  **Modo sem monitor por memória** (`input.memory_ui.enabled`): aciona a UI direto na memória IL2CPP
  (`Button.Press`/`InputField.set_text`/`Toggle.set_isOn`) na **main thread** do jogo (executor
  `MemoryReader.main_thread_call`). É o **único modo suportado pela GUI** — vem **ligado por padrão**
  (`DEFAULT_CONFIG` + a GUI força `True` ao carregar/salvar; não há mais seletor memória/clique nas
  Configurações). O caminho físico por clique segue no código como fallback avançado, ativável só
  editando o `config.json` (ou `--memory-ui`/CLI). **Integrado no `run()`**
  (`login_automation.py`): login (`login_via_memory`), servidor (`select_server_by_memory`),
  personagem (`select_character_by_memory`, entrada adaptativa) e `/offattack`
  (`send_chat_via_memory` no `ChatFrame`). O `relog_orchestrator` herda o flag via `_account_config`
  (deepcopy). Validado ponta a ponta (14/06/2026) sem mouse/teclado/monitor. Ligar implica
  `memory.allow_write`+`allow_remote_calls` (feito automático em `game_state_reader.py`). Pendência:
  abrir o Helper de farm (HOME) por memória. Detalhes: `docs/agente-monitores-desligados.md`.
- **Login do agente**: a GUI (`src/relogbot/gui.py`) abre numa **tela de login** (apelido + código,
  via `ApiClient`) antes de liberar as abas; a sessão (refresh token) é salva em DPAPI
  (`secure_store.save_session`) e restaurada nos próximos arranques. O orquestrador (subprocesso)
  restaura a mesma sessão.
- **URL automática**: `src/relogbot/discovery.py` (`resolve_api_url`) usa o domínio próprio embutido
  (`megamanager.com.br`), com fallback para a URL do Railway se ele estiver fora. Override por
  `backend.api_url`/env `MEGAMU_API_URL` (dev/staging). O usuário não digita domínio.
- **Cadastro de contas**: a aba lista as contas do backend (`/dashboard/live`, as com status) e o
  usuário só preenche a **senha** (individual ou "salvar todas"); `+ Conta manual` como fallback.

## Planos (implementados)
- ~~`docs/plano-agente-relog.md` — relog por memória (RelogBot/IL2CPP) + 2 gatilhos (offattack expirado;
  caiu sem ser morte) + auth do agente por código.~~ **Implementado** (engine em `login_automation.py`;
  gatilhos em `relog_orchestrator.py`; login por apelido+código com sessão DPAPI).
- ~~`docs/plano-deteccao-morte.md` — distinguir morte real (`lastDeath`) de queda comum.~~ **Implementado**
  (coluna `Character.last_known_death_at` + comparação em `_track_status_transition`).

## Deploy (produção)

Mono-deploy via **Docker** (`Dockerfile`, multi-stage) no **Railway** (`railway.toml`):
1. Stage `node:22` builda o frontend (`npm ci && npm run build` → `frontend/dist`).
2. Stage `python:3.12-slim` instala `backend/requirements.txt`, copia o backend e o
   `frontend/dist` (o FastAPI serve o SPA a partir de `/app/frontend/dist`).
3. Entrypoint `backend/start.sh` (de `/app/backend`): mata conexões Postgres ociosas de deploys
   antigos (libera locks de DDL), roda `alembic upgrade head` em loop com retry e sobe
   `uvicorn app.main:app` na `$PORT` (default 8000).

Healthcheck Railway: `GET /health` (`main.py`), timeout 60 s, restart `ON_FAILURE` (3×). O container
roda como **root** de propósito (o Volume do Railway monta como root; necessário p/ o upload do `.exe`
do agente gravar no `AGENT_DOWNLOAD_DIR`).

## Convenções
- Migrations Alembic em `backend/migrations/versions/` (rodam no deploy via `alembic upgrade head`).
- `core/config.py` valida config segura quando `ENVIRONMENT=production` ou cloud detectada (exige
  `DATABASE_URL`, `SECRET_KEY` ≥32 chars, `DATA_ENCRYPTION_KEY` distinta, `CORS_ORIGINS` explícito).
  Docs da API desabilitados em produção (`IS_PRODUCTION`).
- Branch de deploy: **`staging`** (o `master` é espelho/rollback).
- `bin/` (raiz, **não versionado**) é uma cópia local do cliente MEGAMU instalado (`MEGAMU.exe`,
  `GameAssembly.dll`, `UnityPlayer.dll`, `Data/`, etc.) usada como **alvo de teste do agente** — é dela
  que o agente lê a memória IL2CPP. Não faz parte do build nem do deploy; o agente em produção descobre o
  cliente real pelo `config.ini` do launcher (`megamu_config.py`), não por esse diretório.
- `GameAssembly_il2cppdump_*/` (raiz) é um dump IL2CPP do cliente — consulta de referência para achar
  offsets/RVAs de classes e métodos ao mexer no agente.
- `exemplo_megamu_api.py` (raiz) é um script standalone e autossuficiente (só stdlib) que documenta a
  API do **dashboard externo** `dashboard.megamu.net` (POST em lote com `accounts[]/keys[]/keysM[]` →
  `{"chars": {...}}`) e a tabela `MAP_NAMES` — referência viva do formato que o backend consome.
