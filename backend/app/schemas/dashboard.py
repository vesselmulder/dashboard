from pydantic import BaseModel


class DashboardTotals(BaseModel):
    accounts: int = 0
    characters: int = 0
    categories: int = 0
    category_configs: int = 0
    farm_sessions: int = 0
    up_sessions: int = 0
    hunt_sessions: int = 0
    storage_profiles: int = 0
    alerts: int = 0


class DashboardCategoryDistribution(BaseModel):
    category_id: int
    nome: str
    cor: str | None = None
    total_vinculos: int = 0


class DashboardSummaryRead(BaseModel):
    totals: DashboardTotals
    category_distribution: list[DashboardCategoryDistribution] = []


class DashboardLiveRow(BaseModel):
    character_id: int
    account_id: int
    nome: str
    login: str
    classe: str
    resets: int
    level: int
    master_level: int
    ruud: int
    status_geral: str | None = None
    santa_group: int | None = None
    account_observacoes: str | None = None
    character_observacoes: str | None = None
    vip_expira_em: str | None = None
    telemetry_status: str = "nao_sincronizado"
    online: bool | None = None
    server: str | None = None
    map_name: str | None = None
    coordinate: str | None = None
    guild: str | None = None
    friends: str | None = None
    locked: bool | None = None
    mail_subject: str | None = None
    mail_date: str | None = None
    last_attack_at: str | None = None
    last_attack_by: str | None = None
    last_death_at: str | None = None
    last_death_by: str | None = None
    statistic_date: str | None = None
    statistic_last_level: int | None = None
    statistic_last_reset: int | None = None
    statistic_mode: str | None = None
    statistic_offline_count: int | None = None
    source: str | None = None
    # Morte: o agente usa estes campos para NÃO relogar um personagem morto e, no caso
    # de parking, segurar o relog/movimento por ~1h. offline_death_at é o instante
    # ABSOLUTO da morte (ISO-8601 UTC, com fuso) -> o agente ancora a 1h nele, preciso
    # e imune a fuso, mesmo após reiniciar. (Sem estes no schema, o response_model os
    # descartava e o agente nunca via a morte — o hold de morte não funcionava.)
    offline_death: bool = False
    offline_death_pending: bool = False
    offline_death_at: str | None = None
    offattack_active: bool = False
    offattack_remaining: float | None = None
    offattack_status: str | None = None
    relog_blocked: bool = False
    block_reason: str | None = None


class DashboardLiveRead(BaseModel):
    synced_at: str | None = None
    dashboard_status: str | None = None
    dashboard_age_seconds: float | None = None
    cache_status: str | None = None
    cache_age_seconds: float | None = None
    megamu_error: str | None = None
    agent_status: str | None = None
    agent_online: bool = False
    agent_last_seen_at: str | None = None
    agent_last_seen_age_seconds: float | None = None
    agent_config_synced_at: str | None = None
    agent_config_age_seconds: float | None = None
    agent_config_account_count: int | None = None
    rows: list[DashboardLiveRow] = []
