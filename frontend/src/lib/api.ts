import type {
  AdminUserRead,
  AdminUserWithCode,
  AgentDownloadInfo,
  Account,
  AccountPayload,
  AccountUpdatePayload,
  BossLogResponse,
  Category,
  CategoryPayload,
  CategoryUpdatePayload,
  Character,
  CharacterCategoryConfig,
  CharacterCategoryConfigPayload,
  CharacterCategoryConfigUpdatePayload,
  CharacterFilters,
  CharacterRegistry,
  CharacterRegistryFilters,
  CharacterRegistryPayload,
  CharacterRegistrySyncResult,
  CharacterRegistryUpdatePayload,
  CharacterPayload,
  CharacterUpdatePayload,
  DashboardLive,
  DashboardSummary,
  EventsScheduleResponse,
  OffAttackActiveList,
  OffAttackSession,
  SettingRead,
  StorageProfile,
  StorageProfileFilters,
  StorageProfilePayload,
  StorageProfileUpdatePayload,
  TokenRead,
  UserRead,
} from '../types/api'

// Em produção (mesmo servidor), deixar vazio usa URLs relativas.
// Em dev local, definir VITE_API_BASE_URL=http://127.0.0.1:8000 no .env
export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? ''

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

// ── Tokens (auth local nativo) ────────────────────────────────────────────────
// access token em memória; refresh token persistido no localStorage para
// restaurar a sessão entre recarregamentos da página.

const REFRESH_KEY = 'megamu_refresh_token'
let _accessToken: string | null = null

function getAccessToken(): string | null {
  return _accessToken
}

function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY)
}

function storeTokens(tokens: TokenRead) {
  _accessToken = tokens.access_token
  localStorage.setItem(REFRESH_KEY, tokens.refresh_token)
}

export function clearTokens() {
  _accessToken = null
  localStorage.removeItem(REFRESH_KEY)
}

/** Há uma sessão salva (refresh token) para tentar restaurar no boot? */
export function hasStoredSession(): boolean {
  return !!getRefreshToken()
}

// ── Refresh logic (token local) ────────────────────────────────────────────────

let refreshPromise: Promise<boolean> | null = null

async function tryRefresh(): Promise<boolean> {
  const refreshToken = getRefreshToken()
  if (!refreshToken) return false
  try {
    const resp = await fetch(`${API_BASE_URL}/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refreshToken }),
    })
    if (!resp.ok) return false
    const data = (await resp.json()) as TokenRead
    storeTokens(data)
    return true
  } catch {
    return false
  }
}

// ── Core fetch helpers ────────────────────────────────────────────────────

function buildQuery(params: Record<string, string | number | boolean | undefined>) {
  const query = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value === undefined || value === '') return
    query.set(key, String(value))
  })
  const value = query.toString()
  return value ? `?${value}` : ''
}

async function parseError(response: Response) {
  const contentType = response.headers.get('content-type') ?? ''
  if (contentType.includes('application/json')) {
    const payload = await response.json().catch(() => null)
    if (payload && typeof payload === 'object' && 'detail' in payload) {
      const detail = payload.detail
      return typeof detail === 'string' ? detail : JSON.stringify(detail)
    }
    if (payload) return JSON.stringify(payload)
  }
  const text = await response.text().catch(() => '')
  return text || `Erro HTTP ${response.status}`
}

function makeHeaders(init?: RequestInit): Headers {
  const headers = new Headers(init?.headers)
  const token = getAccessToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init?.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  return headers
}

async function doFetch(path: string, init?: RequestInit): Promise<Response> {
  return fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: makeHeaders(init),
  })
}

async function handle401(path: string, init?: RequestInit): Promise<Response | null> {
  // Não tentar refresh para os próprios endpoints de auth (evita loop infinito).
  if (path === '/auth/login' || path === '/auth/refresh') return null
  if (!refreshPromise) {
    refreshPromise = tryRefresh().finally(() => { refreshPromise = null })
  }
  const refreshed = await refreshPromise
  if (!refreshed) {
    clearTokens()
    window.dispatchEvent(new Event('auth:unauthorized'))
    return null
  }
  return doFetch(path, init)
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response = await doFetch(path, init)

  if (response.status === 401) {
    const retried = await handle401(path, init)
    if (!retried) {
      const msg = path.startsWith('/auth/')
        ? await parseError(response)
        : 'Sessão expirada. Por favor, faça login novamente.'
      throw new ApiError(msg, 401)
    }
    response = retried
  }

  if (!response.ok) throw new ApiError(await parseError(response), response.status)
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}


export function getErrorMessage(error: unknown) {
  if (error instanceof ApiError || error instanceof Error) return error.message
  return 'Ocorreu um erro inesperado.'
}

// ── API surface ───────────────────────────────────────────────────────────

export const api = {
  // Auth (login por apelido + código)
  async login(name: string, code: string) {
    const tokens = await request<TokenRead>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ name, code }),
    })
    storeTokens(tokens)
    return tokens
  },

  async logout() {
    const refreshToken = getRefreshToken()
    await request<void>('/auth/logout', {
      method: 'POST',
      body: JSON.stringify({ refresh_token: refreshToken }),
    }).catch(() => undefined)
    clearTokens()
  },

  me() {
    return request<UserRead>('/auth/me')
  },

  changeCode(currentCode: string, newCode: string) {
    return request<void>('/auth/change-code', {
      method: 'POST',
      body: JSON.stringify({ current_code: currentCode, new_code: newCode }),
    })
  },

  // Download do agente (Windows)
  getAgentDownloadInfo() {
    return request<AgentDownloadInfo>('/downloads/agent/info')
  },

  uploadAgentBinary(file: File, version?: string) {
    const form = new FormData()
    form.append('file', file)
    const qs = version ? `?version=${encodeURIComponent(version)}` : ''
    return request<AgentDownloadInfo & { ok: boolean }>(`/downloads/agent${qs}`, {
      method: 'POST',
      body: form,
    })
  },

  getSseToken() {
    return request<{ token: string }>('/auth/sse-token', { method: 'POST' })
  },

  // Dashboard
  getDashboardSummary() {
    return request<DashboardSummary>('/dashboard/summary')
  },

  getDashboardLive() {
    return request<DashboardLive>('/dashboard/live')
  },

  getEventsSchedule() {
    return request<EventsScheduleResponse>('/events/schedule')
  },

  // Boss log
  getBossLog() {
    return request<BossLogResponse>('/boss-log')
  },

  // Admin
  adminListUsers() {
    return request<AdminUserRead[]>('/admin/users')
  },

  adminToggleUserActive(userId: number) {
    return request<AdminUserRead>(`/admin/users/${userId}/active`, { method: 'PATCH' })
  },

  adminCreateUser(payload: { name: string; is_admin?: boolean }) {
    return request<AdminUserWithCode>('/admin/users', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  adminRegenerateCode(userId: number) {
    return request<AdminUserWithCode>(`/admin/users/${userId}/code`, { method: 'POST' })
  },

  adminDeleteUser(userId: number) {
    return request<void>(`/admin/users/${userId}`, { method: 'DELETE' })
  },

  // Accounts
  listAccounts() {
    return request<Account[]>('/accounts')
  },

  createAccount(payload: AccountPayload) {
    return request<Account>('/accounts', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  updateAccount(id: number, payload: AccountUpdatePayload) {
    return request<Account>(`/accounts/${id}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
  },

  deleteAccount(id: number) {
    return request<void>(`/accounts/${id}`, { method: 'DELETE' })
  },

  // Characters
  listCharacters(filters: CharacterFilters = {}) {
    const query = buildQuery({
      account_id: filters.account_id,
      classe: filters.classe,
      status_geral: filters.status_geral,
    })
    return request<Character[]>(`/characters${query}`)
  },

  createCharacter(payload: CharacterPayload) {
    return request<Character>('/characters', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  updateCharacter(id: number, payload: CharacterUpdatePayload) {
    return request<Character>(`/characters/${id}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
  },

  deleteCharacter(id: number) {
    return request<void>(`/characters/${id}`, { method: 'DELETE' })
  },

  // Character Registry
  listCharacterRegistry(filters: CharacterRegistryFilters = {}) {
    const query = buildQuery({
      search: filters.search,
      classe: filters.classe,
      status_geral: filters.status_geral,
      vip_ativo: filters.vip_ativo,
    })
    return request<CharacterRegistry[]>(`/character-registry${query}`)
  },

  createCharacterRegistry(payload: CharacterRegistryPayload) {
    return request<CharacterRegistry>('/character-registry', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  updateCharacterRegistry(id: number, payload: CharacterRegistryUpdatePayload) {
    return request<CharacterRegistry>(`/character-registry/${id}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
  },

  deleteCharacterRegistry(id: number) {
    return request<void>(`/character-registry/${id}`, { method: 'DELETE' })
  },

  syncCharacterRegistry() {
    return request<CharacterRegistrySyncResult>('/character-registry/sync', {
      method: 'POST',
    })
  },

  // Storage Profiles
  listStorageProfiles(filters: StorageProfileFilters = {}) {
    const query = buildQuery({ character_id: filters.character_id })
    return request<StorageProfile[]>(`/storage-profiles${query}`)
  },

  createStorageProfile(payload: StorageProfilePayload) {
    return request<StorageProfile>('/storage-profiles', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  updateStorageProfile(id: number, payload: StorageProfileUpdatePayload) {
    return request<StorageProfile>(`/storage-profiles/${id}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
  },

  deleteStorageProfile(id: number) {
    return request<void>(`/storage-profiles/${id}`, { method: 'DELETE' })
  },

  // Categories
  listCategories() {
    return request<Category[]>('/categories')
  },

  createCategory(payload: CategoryPayload) {
    return request<Category>('/categories', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  updateCategory(id: number, payload: CategoryUpdatePayload) {
    return request<Category>(`/categories/${id}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
  },

  deleteCategory(id: number) {
    return request<void>(`/categories/${id}`, { method: 'DELETE' })
  },

  // Character Category Config
  listCharacterCategoryConfigs(characterId?: number) {
    const query = buildQuery({ character_id: characterId })
    return request<CharacterCategoryConfig[]>(`/character-category-config${query}`)
  },

  createCharacterCategoryConfig(payload: CharacterCategoryConfigPayload) {
    return request<CharacterCategoryConfig>('/character-category-config', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  updateCharacterCategoryConfig(id: number, payload: CharacterCategoryConfigUpdatePayload) {
    return request<CharacterCategoryConfig>(`/character-category-config/${id}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
  },

  deleteCharacterCategoryConfig(id: number) {
    return request<void>(`/character-category-config/${id}`, { method: 'DELETE' })
  },

  // Off Attack
  getOffAttackActive() {
    return request<OffAttackActiveList>('/offattack/active')
  },

  startOffAttack(accountId: number, durationHours?: number) {
    // Sem duração explícita o backend aplica: override da conta → setting → 12h.
    return request<OffAttackSession>(`/offattack/${accountId}/start`, {
      method: 'POST',
      body: JSON.stringify(durationHours ? { duration_hours: durationHours } : {}),
    })
  },

  stopOffAttack(accountId: number) {
    return request<{ message: string }>(`/offattack/${accountId}/stop`, { method: 'POST' })
  },

  expireOffAttack(accountId: number) {
    return request<{ message: string }>(`/offattack/${accountId}/expire`, { method: 'POST' })
  },

  resetAllOffAttacks() {
    return request<{ reset: number }>('/offattack/reset-all', { method: 'POST' })
  },

  expireAllOffAttacks() {
    return request<{ expired: number }>('/offattack/expire-all', { method: 'POST' })
  },

  // Settings
  getSetting(key: string) {
    return request<SettingRead>(`/settings/${encodeURIComponent(key)}`)
  },

  upsertSetting(key: string, valor: string | null) {
    return request<SettingRead>(`/settings/${encodeURIComponent(key)}`, {
      method: 'PUT',
      body: JSON.stringify({ valor }),
    })
  },

  testTelegram(botToken: string, chatId: string) {
    return request<{ ok: boolean }>('/settings/test-telegram', {
      method: 'POST',
      body: JSON.stringify({ bot_token: botToken, chat_id: chatId }),
    })
  },
}
