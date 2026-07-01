# Dashboard

Sistema operacional de gestão de contas e personagens do MEGAMU. Permite monitorar personagens em tempo real, gerenciar categorias, sessões de farm, baús, eventos, boss log e receber notificações no Telegram quando um personagem morrer ou ficar offline.

---

## Stack

| Camada | Tecnologia |
|---|---|
| Backend | FastAPI + Uvicorn |
| Banco de dados | PostgreSQL (produção) / SQLite (desenvolvimento local) |
| ORM | SQLAlchemy + Alembic |
| Autenticação | Login por código (apelido + código), JWT interno (python-jose + passlib/bcrypt) |
| Frontend | React + TypeScript + Vite |
| Agente | Python (Windows, customtkinter) |
| Deploy | Railway (Docker) |

---

## Camadas do projeto

O sistema tem três camadas bem separadas. Regra mental: o **backend** não conhece tela, o **frontend** não
conhece banco, e o **agente** é a única parte que toca no jogo/launcher.

| Camada | Pertence a | Papel |
|---|---|---|
| **Backend** | `backend/` | API FastAPI: banco, autenticação por código, criptografia de segredos, integração com o dashboard MEGAMU. |
| **Frontend** | `frontend/` | Site React. Só conversa com o backend via `src/lib/api.ts`. |
| **Agente** | `agent/` | Programa desktop Windows. Lê o jogo (`config.ini` + dashboard) e faz o relog das contas. |
| Apoio (raiz) | `Dockerfile`, `railway.toml`, `dev-app.*`, `start-local-app.bat`, `setup-startup-task.bat` | Build/deploy e atalhos para rodar backend + frontend juntos. |

Detalhes de arquitetura para quem for mexer no código: ver [`CLAUDE.md`](CLAUDE.md).

## Organização do repositório (mono-repo)

**Decisão:** backend, frontend e agente ficam juntos num único repositório (mono-repo). Motivo: o backend já
serve o frontend e ambos publicam juntos no Railway (um único deploy), e compartilham o contrato da API —
manter no mesmo lugar simplifica o desenvolvimento. Separar em repositórios independentes não está planejado.

---

## Funcionalidades

### Dashboard
- Visão ao vivo de todos os personagens cadastrados: status online/offline, mapa, servidor, coordenadas, guilda, amigos, baú, último ataque/morte
- Detecção automática de relog rápido (personagem morreu e reconectou entre dois polls)
- Integração com agente local (sincronização via snapshots) e com dashboard.megamu.net
- Resumo de totais: contas, personagens, categorias, sessões de farm/up/hunt, baús
- Distribuição de personagens por categoria

### Personagens
- Cadastro unificado: login da conta + personagem na mesma tela
- Edição de classe, resets, level, master level, ruud, observações, status
- Chaves de conta (key / keym) com criptografia em repouso
- Vinculação a categorias operacionais (farm, upando, mula_hunt, baú, evento, parado, reserva e personalizadas)
- Histórico de transições de status (online/offline, relog detectado)

### Categorias
- CRUD completo com nome e cor personalizados
- Categorias iniciais semeadas automaticamente
- Distribuição visual no dashboard

### Baús (Storage)
- Perfis de baú vinculados a personagens
- Gerenciamento de itens armazenados

### Boss Log
- Registro e consulta de bosses abatidos

### Eventos
- Agenda de eventos do servidor com horários por dia da semana
- Filtro por dia com marcação visual de horários já passados (vermelho)
- Fuso horário configurável (padrão UTC-3, horário de Brasília)

### Notificações Telegram
- Alerta de morte: `💀 <personagem> morreu e reconectou`
- Alerta de offline: `⚠️ <personagem> ficou offline`
- Configuração individual por usuário (cada um usa seu próprio bot e chat ID)
- Cache de 60s das configurações para evitar consultas excessivas ao banco

### Painel Admin (Acessos)
- Criar acessos com **apelido** — o sistema **gera um código** de login (mostrado uma vez para copiar)
- **Gerar novo código** para um acesso (invalida o anterior)
- Listagem de todos os acessos com contagem de personagens e contas
- Ativar / desativar e apagar acessos
- Proteções: admin não pode desativar/apagar a própria conta nem o último admin ativo

### Autenticação
- **Login por código:** cada pessoa entra com **apelido + código**; o código é gerado pelo dono (admin).
- **Sem auto-cadastro:** ninguém se cadastra sozinho — os acessos são criados no painel Admin.
- Dono (admin) é provisionado no arranque via `OWNER_NAME` + `OWNER_LOGIN_CODE`.
- JWT interno (access + refresh) e rate limiting em endpoints sensíveis.

### Configurações
- Tipos de farm personalizados (aparecem no cadastro de personagens e no dashboard)
- Configuração de notificações Telegram (token, chat ID, toggle de ativação)

### Off-Attack
- Monitoramento de sessões de ataque offline

### Agente local
- Recebe snapshots de telemetria do agente instalado na máquina do usuário
- Sincroniza status, localização, inventário e estatísticas dos personagens

---

## Estrutura do projeto

```
backend/
  app/
    api/routes/       # Endpoints FastAPI
    core/             # Config, database, deps, segurança
    models/           # Modelos SQLAlchemy
    schemas/          # Schemas Pydantic
    services/         # Lógica de negócio
  alembic/            # Migrations
  requirements.txt
frontend/
  src/
    components/       # Componentes reutilizáveis
    contexts/         # AuthContext
    hooks/            # Hooks customizados
    lib/              # api.ts, mock-data
    pages/            # Páginas da aplicação
    types/            # Tipos TypeScript
agent/                # Agente local (Windows)
Dockerfile
railway.toml
```

---

## Rotas do frontend

| Rota | Descrição |
|---|---|
| `/dashboard` | Visão ao vivo dos personagens |
| `/characters` | Cadastro e edição de personagens |
| `/storage` | Perfis de baú |
| `/boss-log` | Registro de bosses |
| `/events` | Agenda de eventos |
| `/settings` | Configurações da conta |
| `/admin` | Painel administrativo (admin only) |

---

## Endpoints principais da API

| Método | Rota | Descrição |
|---|---|---|
| POST | `/auth/login` | Login por apelido + código (retorna JWT) |
| POST | `/auth/refresh` | Renova o token de acesso |
| GET | `/dashboard/summary` | Totais e distribuição |
| GET | `/dashboard/live` | Status ao vivo dos personagens |
| GET/POST/PUT/DELETE | `/character-registry` | Cadastro unificado de conta + personagem |
| GET/POST/PUT/DELETE | `/characters` | Personagens |
| GET/POST/PUT/DELETE | `/accounts` | Contas |
| GET/POST/PUT/DELETE | `/categories` | Categorias |
| GET/POST/PUT/DELETE | `/storage-profiles` | Perfis de baú |
| GET | `/boss-log` | Boss log |
| GET | `/events` | Eventos |
| GET/PUT | `/settings` | Configurações por chave |
| POST | `/settings/test-telegram` | Teste de notificação Telegram |
| GET/POST/PATCH/DELETE | `/admin/users` | Gerenciar acessos: listar, criar (gera código), ativar/desativar, apagar (admin) |
| POST | `/admin/users/{id}/code` | Gera um novo código para o acesso (admin) |
| POST | `/agent/snapshot` | Recebe telemetria do agente local |
| GET | `/health` | Health check |

Documentação interativa disponível em `/docs` (desativada em produção).

---

## Como rodar localmente

### Pré-requisitos
- Python 3.11+
- Node.js 18+ e npm

### Backend

```bash
cd backend
python -m venv .venv

# Windows
.venv\Scripts\activate
# Linux/macOS
source .venv/bin/activate

pip install -r requirements.txt
uvicorn app.main:app --reload
```

### Frontend

```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1
```

O frontend estará em `http://127.0.0.1:5173` e o backend em `http://127.0.0.1:8000`.

Crie `frontend/.env` a partir de `frontend/.env.example` para apontar o frontend para outra URL de API se necessário.

---

## Modo aplicativo local (uso diário sem IDE)

O backend serve o frontend compilado em uma única URL.

### Iniciar / parar

Clique duas vezes em `start-local-app.bat` na raiz do projeto. O script:
- Garante o build do frontend
- Inicia a API em `http://127.0.0.1:8000`
- Abre o Dashboard automaticamente no navegador

Argumentos opcionais:
```
start-local-app.bat start    # inicia
start-local-app.bat stop     # para
start-local-app.bat status   # exibe o estado atual
```

### Inicialização automática no login do Windows

Execute `setup-startup-task.bat` uma vez. Isso cria a tarefa agendada `Dashboard Local` que inicia o app a cada login.

### Dependências necessárias

Se o ambiente Python ainda não existir:
```bash
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

---

## Modo desenvolvimento (hot reload)

```
dev-app.bat           # inicia backend + frontend
dev-app.bat stop      # para tudo
dev-app.bat restart   # reinicia tudo
dev-app.bat status    # mostra o que está rodando
```

---

## Deploy (Railway)

O projeto usa Docker. O `Dockerfile` compila o frontend e inicia o backend, que serve os arquivos estáticos.

```toml
# railway.toml
[build]
dockerfilePath = "Dockerfile"

[deploy]
healthcheckPath = "/health"
```

Variáveis de ambiente esperadas em produção:

| Variável | Descrição |
|---|---|
| `DATABASE_URL` | URL do PostgreSQL (Railway injeta automaticamente) |
| `SECRET_KEY` | Chave secreta para assinar os JWTs (32+ caracteres) |
| `DATA_ENCRYPTION_KEY` | Chave de criptografia dos segredos das contas (32+ chars, **diferente** da SECRET_KEY). ⚠️ não troque depois de ter dados |
| `CORS_ORIGINS` | Origens permitidas (ex: `https://meuapp.up.railway.app`) |
| `ENVIRONMENT` | `production` para desativar `/docs` e `/redoc` e exigir config segura |
| `OWNER_NAME` | Apelido do dono (admin) provisionado no arranque |
| `OWNER_LOGIN_CODE` | Código de login do dono (admin) |
| `MEGAMU_DASHBOARD_URL` | URL do dashboard.megamu.net |
| `SERVER_DASHBOARD_FETCH_ENABLED` | `true` para ativar integração com o dashboard |

> `OWNER_CLAIM_EMAIL` é opcional e temporário: faz o login do dono assumir uma conta antiga existente (pelo
> e-mail). Remova após consolidar.

### Branches

| Branch | Papel |
|---|---|
| `staging` | Branch de deploy atual no Railway (código em produção). |
| `master` | Espelho/rollback do `staging`. |

---

## Agente local

O agente é um executável Windows que sincroniza dados dos personagens com o backend.

Build:
```powershell
$env:MEGAMU_AGENT_API_URL = "https://seu-app.up.railway.app"
# Opcional — assina o executável se houver certificado:
$env:MEGAMU_CODE_SIGNING_PFX = "C:\caminho\certificado.pfx"
$env:MEGAMU_CODE_SIGNING_PASSWORD = "senha"

agent\build-gui.bat
# Saída: agent\dist\Dashboard.exe
```

---

## Notificações Telegram — como configurar

1. Abra o Telegram e procure por **@BotFather**
2. Envie `/newbot` e siga as instruções — copie o **token** gerado
3. Mande qualquer mensagem para o bot criado
4. Acesse `https://api.telegram.org/bot<TOKEN>/getUpdates` e copie o `chat.id`
5. Na aba **Configurações → Telegram**, cole o token e o chat ID
6. Clique em **Testar** para confirmar, depois em **Salvar**

Notificações disparadas:
- `💀 <personagem> morreu e reconectou` — relog rápido detectado
- `⚠️ <personagem> ficou offline` — personagem ficou offline

---

## Regras de negócio principais

- A categoria pertence ao personagem, não à conta
- O fluxo atual assume 1 conta por personagem
- Configurações de Telegram são por usuário — cada um usa seu próprio bot
- Em produção, `/docs` e `/redoc` ficam desativados
