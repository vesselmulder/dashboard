# Plano — Agente local / novo relog (RelogBot)

> **O plano detalhado e autossuficiente vive junto do código do RelogBot, em `D:\git\Relog\PLANO-MEGAMU.md`.**
>
> Motivo: o trabalho do agente é feito **dentro da pasta `D:\git\Relog`** (o projeto RelogBot), que não tem
> acesso a este repositório do backend. Por isso o plano foi escrito lá, com todo o contexto e o contrato de
> API embutidos.

## Resumo (o que será feito no RelogBot)
Transformar o RelogBot (hoje bot standalone de 1 conta, login por leitura de memória IL2CPP) no **agente do
Dashboard**:
1. **Relogar por gatilhos do dashboard:** quando o **offattack expira** e quando a conta **cai sem ser
   morte** (este último depende do plano [`plano-deteccao-morte.md`](plano-deteccao-morte.md)).
2. **Ler o `config.ini` do launcher e sincronizar as contas** no cadastro (via `POST /agent/config`).

Decisões: senha de cada conta **armazenada localmente no agente**; login do agente por **apelido + código**.

Endpoints do backend que o agente usa: `/auth/login`, `/auth/refresh`, `/agent/config`,
`/agent/offattack/expired`, `/agent/relog/confirm`, `/dashboard/live`, `/agent/ping` — detalhados (com
exemplos de request/response) em `D:\git\Relog\PLANO-MEGAMU.md`.
