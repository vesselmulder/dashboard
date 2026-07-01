export interface Account {
  id: number
  login: string
  vip_ativo: boolean
  vip_expira_em: string | null
  observacoes: string | null
  tags: string | null
  has_senha?: boolean
  has_email_recuperacao?: boolean
  has_key?: boolean
  has_keym?: boolean
}

export interface AccountPayload {
  login: string
  senha: string
  email_recuperacao: string | null
  key: string | null
  keym: string | null
  vip_ativo: boolean
  vip_expira_em: string | null
  observacoes: string | null
  tags: string | null
}

export type AccountUpdatePayload = Partial<AccountPayload>

export interface Character {
  id: number
  account_id: number
  nome: string
  classe: string
  resets: number
  level: number
  master_level: number
  ruud: number
  status_geral: string | null
  observacoes: string | null
}

export interface CharacterPayload {
  account_id: number
  nome: string
  classe: string
  resets: number
  level: number
  master_level: number
  ruud: number
  status_geral: string | null
  observacoes: string | null
}

export type CharacterUpdatePayload = Partial<CharacterPayload>

export interface CharacterFilters {
  account_id?: number
  classe?: string
  status_geral?: string
}

export interface CharacterRegistry {
  account_id: number
  character_id: number
  login: string
  vip_ativo: boolean
  vip_expira_em: string | null
  account_observacoes: string | null
  tags: string | null
  nome: string
  classe: string
  resets: number
  level: number
  master_level: number
  ruud: number
  status_geral: string | null
  santa_group: number | null
  character_observacoes: string | null
  offattack_duration_hours: number | null
  has_senha?: boolean
  has_key?: boolean
  has_keym?: boolean
  has_email_recuperacao?: boolean
}

export interface CharacterRegistryPayload {
  login: string
  vip_ativo?: boolean
  vip_expira_em?: string | null
  account_observacoes: string | null
  tags?: string | null
  nome: string
  classe: string
  resets: number
  level: number
  master_level: number
  ruud: number
  status_geral: string | null
  santa_group?: number | null
  character_observacoes: string | null
  offattack_duration_hours?: number | null
}

export type CharacterRegistryUpdatePayload = Partial<CharacterRegistryPayload>

export interface CharacterRegistryFilters {
  search?: string
  classe?: string
  status_geral?: string
  vip_ativo?: boolean
}

export interface CharacterRegistrySyncResult {
  synced_at: string
  updated: string[]
  skipped: string[]
  error: string | null
}

export interface StorageProfile {
  id: number
  character_id: number
  character_nome: string
  account_login: string
  character_classe: string
  tipo_armazenamento: string | null
  categoria_item: string | null
  subcategoria_item: string | null
  lotacao_estimada: number | null
  ultima_movimentacao: string | null
  regra_destino: string | null
  observacoes: string | null
}

export interface StorageProfilePayload {
  character_id: number
  tipo_armazenamento: string | null
  categoria_item: string | null
  subcategoria_item: string | null
  lotacao_estimada: number | null
  ultima_movimentacao: string | null
  regra_destino: string | null
  observacoes: string | null
}

export type StorageProfileUpdatePayload = Partial<StorageProfilePayload>

export interface StorageProfileFilters {
  character_id?: number
}

export interface Category {
  id: number
  nome: string
  descricao: string | null
  cor: string | null
  ativo: boolean
}

export interface CategoryPayload {
  nome: string
  descricao: string | null
  cor: string | null
  ativo: boolean
}

export type CategoryUpdatePayload = Partial<CategoryPayload>

export interface CharacterCategoryConfig {
  id: number
  character_id: number
  category_id: number
  prioridade: number
  status: string | null
  configuracoes_json: string | null
  observacoes: string | null
}

export interface CharacterCategoryConfigPayload {
  character_id: number
  category_id: number
  prioridade: number
  status: string | null
  configuracoes_json: string | null
  observacoes: string | null
}

export type CharacterCategoryConfigUpdatePayload = Partial<CharacterCategoryConfigPayload>

export interface DashboardTotals {
  accounts: number
  characters: number
  categories: number
  category_configs: number
  farm_sessions: number
  up_sessions: number
  hunt_sessions: number
  storage_profiles: number
  alerts: number
}

export interface DashboardCategoryDistribution {
  category_id: number
  nome: string
  cor: string | null
  total_vinculos: number
}

export interface DashboardSummary {
  totals: DashboardTotals
  category_distribution: DashboardCategoryDistribution[]
}

export interface DashboardLiveRow {
  character_id: number
  account_id: number
  nome: string
  login: string
  classe: string
  resets: number
  level: number
  master_level: number
  ruud: number
  status_geral: string | null
  santa_group: number | null
  account_observacoes: string | null
  character_observacoes: string | null
  vip_expira_em: string | null
  telemetry_status: string
  online: boolean | null
  server: string | null
  map_name: string | null
  coordinate: string | null
  guild: string | null
  friends: string | null
  locked: boolean | null
  mail_subject: string | null
  mail_date: string | null
  last_attack_at: string | null
  last_attack_by: string | null
  last_death_at: string | null
  last_death_by: string | null
  statistic_date: string | null
  statistic_last_level: number | null
  statistic_last_reset: number | null
  statistic_mode: string | null
  statistic_offline_count: number | null
  source: string | null
  offattack_active: boolean
  offattack_remaining: number | null
  offattack_status: string | null
  offattack_duration_hours?: number | null
}

export interface DashboardLive {
  synced_at: string | null
  dashboard_status: string | null
  dashboard_age_seconds: number | null
  cache_status: string | null
  cache_age_seconds: number | null
  megamu_error: string | null
  agent_status: string | null
  agent_online: boolean
  agent_last_seen_at: string | null
  agent_last_seen_age_seconds: number | null
  agent_config_synced_at: string | null
  agent_config_age_seconds: number | null
  agent_config_account_count: number | null
  rows: DashboardLiveRow[]
}

/* ── Boss Log ── */

export interface BossLogEntry {
  datetime: string
  boss: string
  player: string
  server: string
  location: string
}

export interface BossLogResponse {
  entries: BossLogEntry[]
  count: number
}

/* Eventos */

export interface EventScheduleItem {
  day: number
  time: string
}

export type EventRead =
  | {
      name: string
      type: 'daily'
      times: string[]
    }
  | {
      name: string
      type: 'weekly'
      schedule: EventScheduleItem[]
    }
  | {
      name: string
      type: 'respawn'
      respawn: string
    }

export interface EventsScheduleResponse {
  source: string
  synced_at: string
  server_now: string
  server_utc_offset_hours: number
  events: EventRead[]
}

/* ── Off Attack ── */

export interface OffAttackSession {
  id: number
  account_id: number
  login: string
  nome: string
  duration_hours: number
  status: string
  started_at: string
  ended_at: string | null
  remaining_seconds: number
  progress_pct: number
}

export interface OffAttackActiveList {
  sessions: OffAttackSession[]
}

/* ── Settings ── */

export interface SettingRead {
  id: number
  chave: string
  valor: string | null
}

/* ── Auth ── */

export interface TokenRead {
  access_token: string
  refresh_token: string
  token_type: string
}

export interface UserRead {
  id: number
  name: string | null
  is_active: boolean
  is_admin: boolean
  created_at: string
}


export interface AdminUserRead {
  id: number
  name: string | null
  is_active: boolean
  is_admin: boolean
  created_at: string
  character_count: number
  account_count: number
}

export interface AdminUserWithCode extends AdminUserRead {
  code: string
}

export interface AgentDownloadInfo {
  available: boolean
  filename?: string
  size?: number
  version?: string | null
  sha256?: string | null
  uploaded_at?: string | null
}
