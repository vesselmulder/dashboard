# Plano — Detecção precisa de "morte" × "queda por outro motivo"

> **Status:** ✅ IMPLEMENTADO (2026-06-05). `_track_status_transition` compara `last_death_at` com a
> nova coluna `Character.last_known_death_at` (migration `a7b9c1d2e3f4`). Morte → Telegram "💀 morreu"
> (não reloga); queda sem morte → "⚠️ caiu (sem ser morte)". Imune a fuso horário. O agente já espelhava
> essa lógica e não precisou mudar. O texto abaixo é o plano original, mantido para histórico.

## Problema
Hoje o sistema **confunde morte com queda comum**. A notificação "💀 morreu e reconectou" dispara em casos
que não foram morte (queda de internet, fechar o jogo, etc.), porque a detecção usa um contador genérico de
desconexões em vez do sinal real de morte.

## Onde está (verificado no código)
- Arquivo: `backend/app/services/dashboard_service.py`, método
  `DashboardService._track_status_transition(db, character, is_online, current_offline_count)`.
- A lógica atual decide:
  - **"relog_detected" / "morreu e reconectou":** quando o char está `online` em duas leituras seguidas, mas
    `statisticOfflineCount` **subiu**. → mas `statisticOfflineCount` sobe em **qualquer** desconexão, não só
    morte. **Esta é a imprecisão.**
  - **"went_offline":** `online` passou de 1 → 0.
  - também registra aumento de `offline_count` em offline→offline.
- As notificações saem em `DashboardService._dispatch_telegram_notifications` ("💀 ... morreu e reconectou"
  e "⚠️ ... ficou offline").
- Essa função é chamada nos **dois caminhos**: fetch direto do dashboard MEGAMU (`_build_live`) e snapshot
  do agente (`_apply_agent_snapshot_to_row`).

## Sinal correto (já disponível, não usado para isso)
O dashboard MEGAMU já devolve por personagem (capturado em `dashboard_service` e em
`backend/app/api/routes/agent.py:_apply_agent_snapshot`):
- `lastDeath` → `row["last_death_at"]` / `AgentLiveSnapshot.last_death_at` (data/hora da última morte);
- `lastDeathName` → `row["last_death_by"]` / `last_death_by` (quem matou).

Hoje esses campos são **apenas exibidos**, não entram na decisão de "morreu".

## Plano de implementação

### 1. Guardar o último `last_death_at` conhecido por personagem
Para detectar **mudança** entre leituras. Duas opções:
- **(Recomendado)** nova coluna `Character.last_known_death_at` (migração Alembic simples, encadeada após o
  head atual) — fácil de comparar e persistir; **ou**
- reaproveitar `CharacterStatusTransition` (já registra histórico) guardando o `last_death_at` observado em
  cada transição.

### 2. Reescrever a classificação em `_track_status_transition`
Passar `last_death_at` (texto vindo do dashboard/snapshot) para a função e comparar com o último conhecido:
- **Morte real:** `last_death_at` **mudou** (mais novo que o guardado) → evento "morte" (com `last_death_by`).
  - Notificação: `💀 {nome} morreu (por {quem})`.
- **Queda por outro motivo:** ficou `online=false` (ou `offline_count` subiu) **sem** `last_death_at` novo →
  evento "queda".
  - Notificação: `⚠️ {nome} caiu (sem ser morte)`.
- Parar de usar `statisticOfflineCount` como sinônimo de morte (no máximo como reforço de "houve desconexão").
- Atualizar `last_known_death_at` ao processar cada leitura.

### 3. Ajustar as notificações
Em `_dispatch_telegram_notifications`, refletir os novos tipos de evento ("morte" com nome de quem matou;
"queda"). Manter o gate de Telegram (settings por usuário) como está.

### 4. Expor para o relog (liga com `docs/plano-agente-relog.md`)
Com a classificação correta, o **gatilho 2 do relog** ("caiu por outro motivo que não morte") fica preciso:
relogar quem **caiu sem morte**. (Mortes podem ter tratamento próprio depois.) Sugestão: um endpoint
`GET /agent/relog/needed` que devolve contas com offattack **ativo** + offline persistente (2+ leituras) +
**sem morte nova**.

### 5. Validar o campo `lastDeath` com dados reais
Antes de confiar 100%, confirmar com dados reais do dashboard MEGAMU:
- formato do `lastDeath` (texto legível? timestamp? em segundos?);
- se atualiza de forma confiável a cada morte;
- comportamento em manutenção/reset do servidor (pode mudar/zerar) — ajustar o comparador conforme isso.

## Arquivos a mudar
- `backend/app/services/dashboard_service.py` — lógica de `_track_status_transition` e mensagens.
- (Opcional) `backend/app/models/character.py` + nova migração em `backend/migrations/versions/` para
  `last_known_death_at`.
- (Se fizer o gatilho 2) `backend/app/api/routes/agent.py` — novo endpoint `GET /agent/relog/needed`.

## Verificação (quando implementar)
Simular 2 leituras consecutivas:
- (a) `last_death_at` **avança** → classifica **"morte"** e notifica com o nome de quem matou.
- (b) `online` cai e `offline_count` sobe, mas `last_death_at` **igual** → classifica **"queda"**.
- conferir que a notificação corresponde e que o gatilho de relog (se implementado) só pega o caso (b).

## Adendo (2026-06-12): janela de confirmação na queda

Incidente: 4 personagens mortos por player às 00:48:57 foram notificados como "⚠️ caiu (sem ser
morte)" — a fonte atualizou o `lastDeath` **depois** do `online` virar 0, e a classificação era feita
no mesmo tick da queda. A janela de graça (`PENDING_DEATH_GRACE_SECONDS`) só cobria o sentido
morte→queda.

Correção (implementada): a queda (online 1→0) sem morte vista abre uma **janela de confirmação**
(`Character.offline_check_since`, persistida; `OFFLINE_DEATH_CONFIRM_SECONDS`, default 120 s):

- nada é notificado e o `/dashboard/live` expõe `offline_death_pending=True` (o agente não reloga);
- `lastDeath` mais novo chega dentro da janela → notificação única "💀 morreu" + `offline_death`;
- janela vence sem morte → notificação única "⚠️ caiu (sem ser morte)";
- voltou online dentro da janela → nenhum aviso (quedas momentâneas deixam de notificar);
- durante a janela, contas com snapshot do agente também consultam o dashboard externo e o
  `lastDeath` mais novo das duas fontes é usado (o snapshot pode parar no valor antigo após a
  desconexão, com o jogo na tela de login).

Nunca notifica duas vezes: a classificação só sai quando confirmada.
