import { type FormEvent, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { DataTable } from '../components/DataTable'
import type { DataTableColumn } from '../components/DataTable'
import { MetricCard } from '../components/MetricCard'
import { PageHeader } from '../components/PageHeader'
import { StatusBadge } from '../components/StatusBadge'
import { useAppShell } from '../components/useAppShell'
import { useFarmTypes } from '../hooks/useFarmTypes'
import { API_BASE_URL, api, getErrorMessage } from '../lib/api'
import type { DashboardLive, DashboardLiveRow } from '../types/api'

const MEGAMU_CLASSES = [
  'Blade Knight',
  'Soul Master',
  'Elf',
  'Magic Gladiator',
  'Dark Lord',
  'Rage Fighter',
  'Summoner',
  'Grow Lancer',
  'Rune Wizard',
  'Slayer',
]

const FARM_PREFIX = 'farm - '
const AGENT_ONLINE_SECONDS = 180
const SANTA_GROUP_SIZE = 5
const SANTA_MAX_GROUP = 99
const EMPTY_DASHBOARD_ROWS: DashboardLiveRow[] = []

interface SantaGroup {
  key: string
  label: string
  groupNumber: number | null
  rows: DashboardLiveRow[]
}

interface GroupedRows {
  farm: DashboardLiveRow[]
  up: DashboardLiveRow[]
  santa: DashboardLiveRow[]
  outros: DashboardLiveRow[]
}

function sortByFarmTypeThenMapThenServer(rows: DashboardLiveRow[]): DashboardLiveRow[] {
  return rows.slice().sort((a, b) => {
    const typeA = (a.status_geral ?? '').toLowerCase().trim()
    const typeB = (b.status_geral ?? '').toLowerCase().trim()
    if (typeA !== typeB) return typeA.localeCompare(typeB)
    const mapA = (a.map_name ?? '').toLowerCase()
    const mapB = (b.map_name ?? '').toLowerCase()
    if (mapA !== mapB) return mapA.localeCompare(mapB)
    const svA = (a.server ?? '').toLowerCase()
    const svB = (b.server ?? '').toLowerCase()
    return svA.localeCompare(svB, undefined, { numeric: true })
  })
}

function sortByMapThenServer(rows: DashboardLiveRow[]): DashboardLiveRow[] {
  return rows.slice().sort((a, b) => {
    const mapA = (a.map_name ?? '').toLowerCase()
    const mapB = (b.map_name ?? '').toLowerCase()
    if (mapA !== mapB) return mapA.localeCompare(mapB)
    const svA = (a.server ?? '').toLowerCase()
    const svB = (b.server ?? '').toLowerCase()
    return svA.localeCompare(svB, undefined, { numeric: true })
  })
}

function getSantaGroupNumber(row: DashboardLiveRow): number | null {
  return Number.isInteger(row.santa_group) && row.santa_group != null && row.santa_group > 0 ? row.santa_group : null
}

function groupSantaRows(rows: DashboardLiveRow[]): SantaGroup[] {
  const ungrouped: DashboardLiveRow[] = []
  const grouped = new Map<number, DashboardLiveRow[]>()

  for (const row of rows) {
    const groupNumber = getSantaGroupNumber(row)
    if (groupNumber == null) {
      ungrouped.push(row)
      continue
    }
    grouped.set(groupNumber, [...(grouped.get(groupNumber) ?? []), row])
  }

  const result: SantaGroup[] = []
  if (ungrouped.length > 0) {
    result.push({ key: 'unassigned', label: 'Sem grupo', groupNumber: null, rows: ungrouped })
  }

  for (const groupNumber of Array.from(grouped.keys()).sort((a, b) => a - b)) {
    result.push({
      key: `group-${groupNumber}`,
      label: `Grupo ${groupNumber}`,
      groupNumber,
      rows: grouped.get(groupNumber) ?? [],
    })
  }

  return result
}

function getSantaGroupCounts(rows: DashboardLiveRow[]): Map<number, number> {
  const counts = new Map<number, number>()
  for (const row of rows) {
    const groupNumber = getSantaGroupNumber(row)
    if (groupNumber != null) {
      counts.set(groupNumber, (counts.get(groupNumber) ?? 0) + 1)
    }
  }
  return counts
}

function getSantaGroupOptions(rows: DashboardLiveRow[]): number[] {
  const maxAssignedGroup = rows.reduce((max, row) => Math.max(max, getSantaGroupNumber(row) ?? 0), 0)
  const nextRequiredGroup = Math.floor(rows.length / SANTA_GROUP_SIZE) + 1
  const maxGroup = Math.min(SANTA_MAX_GROUP, Math.max(1, maxAssignedGroup + 1, nextRequiredGroup))
  return Array.from({ length: maxGroup }, (_, index) => index + 1)
}

function groupRowsByCategory(rows: DashboardLiveRow[]): GroupedRows {
  const groups: GroupedRows = { farm: [], up: [], santa: [], outros: [] }
  for (const row of rows) {
    const s = (row.status_geral ?? '').toLowerCase().trim()
    if (s.startsWith(FARM_PREFIX)) groups.farm.push(row)
    else if (s === 'up') groups.up.push(row)
    else if (s === 'santa') groups.santa.push(row)
    else groups.outros.push(row)
  }
  groups.farm = sortByFarmTypeThenMapThenServer(groups.farm)
  groups.up = sortByMapThenServer(groups.up)
  groups.santa = sortByMapThenServer(groups.santa)
  groups.outros = sortByMapThenServer(groups.outros)
  return groups
}

function extractFarmType(statusGeral: string | null): string {
  const s = (statusGeral ?? '').toLowerCase().trim()
  if (s.startsWith(FARM_PREFIX)) {
    const type = s.slice(FARM_PREFIX.length).trim()
    return type.charAt(0).toUpperCase() + type.slice(1)
  }
  return '—'
}

function formatVipExpiry(value: string | null): { label: string; tone: 'success' | 'warning' | 'danger' | 'neutral' } {
  if (!value) {
    return { label: 'Sem VIP', tone: 'neutral' }
  }

  const expiry = new Date(value)
  const now = new Date()
  const diffMs = expiry.getTime() - now.getTime()

  if (diffMs <= 0) {
    return { label: 'Expirado', tone: 'danger' }
  }

  const totalHours = Math.floor(diffMs / (1000 * 60 * 60))
  const days = Math.floor(totalHours / 24)
  const hours = totalHours % 24

  if (days > 0) {
    return { label: `${days}d ${hours}h`, tone: days <= 3 ? 'warning' : 'success' }
  }

  return { label: `${hours}h`, tone: 'warning' }
}

function formatOptionalNumber(value: number | null): string {
  return value != null ? String(value) : '—'
}

function formatLocked(value: boolean | null): string {
  if (value === true) return 'Sim'
  if (value === false) return 'Não'
  return '—'
}

function formatCountdown(totalSeconds: number): string {
  if (totalSeconds <= 0) return '00:00:00'
  const h = Math.floor(totalSeconds / 3600)
  const m = Math.floor((totalSeconds % 3600) / 60)
  const s = Math.floor(totalSeconds % 60)
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function getCountdownTone(remaining: number, totalHours: number): 'success' | 'warning' | 'danger' {
  const totalSeconds = totalHours * 3600
  const pct = remaining / totalSeconds
  if (pct <= 0.05) return 'danger'
  if (pct <= 0.15) return 'warning'
  return 'success'
}

function getOffAttackStatusLabel(status: string): { label: string; tone: 'success' | 'warning' | 'danger' | 'neutral' } {
  switch (status) {
    case 'active': return { label: 'Ativo', tone: 'success' }
    case 'expired': return { label: 'Expirado', tone: 'danger' }
    case 'offline': return { label: 'Caiu!', tone: 'danger' }
    case 'dead': return { label: 'Morreu!', tone: 'danger' }
    case 'stopped': return { label: 'Parado', tone: 'neutral' }
    default: return { label: status, tone: 'neutral' }
  }
}

/* ── Drawer Content with view/edit ── */

function formatAge(value: number | null | undefined, tickElapsed: number): string {
  if (value == null) return 'nunca'
  const total = Math.max(0, Math.floor(value + tickElapsed))
  if (total < 5) return 'agora'
  if (total < 60) return `${total}s`
  const minutes = Math.floor(total / 60)
  if (minutes < 60) return `${minutes}min`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h`
  return `${Math.floor(hours / 24)}d`
}

function elapsedSeconds(value: number | null | undefined, tickElapsed: number): number | null {
  if (value == null) return null
  return Math.max(0, Math.floor(value + tickElapsed))
}

function isAgentOnline(data: DashboardLive | null, tickElapsed: number): boolean {
  const age = elapsedSeconds(data?.agent_last_seen_age_seconds, tickElapsed)
  return age != null && age <= AGENT_ONLINE_SECONDS
}

function formatAgentStatus(data: DashboardLive | null, tickElapsed: number): string {
  if (!data) return 'Agente aguardando'
  if (!data.agent_last_seen_at) return 'Agente nunca visto'
  return isAgentOnline(data, tickElapsed)
    ? `Agente online ha ${formatAge(data.agent_last_seen_age_seconds, tickElapsed)}`
    : `Agente offline ha ${formatAge(data.agent_last_seen_age_seconds, tickElapsed)}`
}

function formatConfigStatus(data: DashboardLive | null, tickElapsed: number): string {
  if (!data?.agent_config_synced_at) return 'Config nao sincronizado'
  const count = data.agent_config_account_count ?? 0
  return `Config ha ${formatAge(data.agent_config_age_seconds, tickElapsed)} (${count})`
}

function formatDashboardStatus(data: DashboardLive | null, tickElapsed: number): string {
  if (!data?.synced_at) return 'Dashboard aguardando'
  if (data.cache_status === 'stale') return `Dashboard cache ha ${formatAge(data.dashboard_age_seconds, tickElapsed)}`
  return `Dashboard ha ${formatAge(data.dashboard_age_seconds, tickElapsed)}`
}

function toDatetimeLocal(value: string | null): string {
  if (!value) return ''
  const d = new Date(value)
  if (isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function DrawerContent({ row, farmTypes, onSaved }: { row: DashboardLiveRow; farmTypes: string[]; onSaved: () => void }) {
  const [editing, setEditing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)

  const [form, setForm] = useState({
    nome: row.nome,
    classe: row.classe,
    level: String(row.level),
    resets: String(row.resets),
    master_level: String(row.master_level),
    ruud: String(row.ruud),
    status_geral: row.status_geral ?? '',
    santa_group: row.santa_group ? String(row.santa_group) : '',
    vip_expira_em: toDatetimeLocal(row.vip_expira_em),
    account_observacoes: row.account_observacoes ?? '',
    character_observacoes: row.character_observacoes ?? '',
  })

  function handleField(field: string, value: string) {
    setForm((prev) => ({ ...prev, [field]: value }))
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    setSaveError(null)

    try {
      await api.updateCharacterRegistry(row.character_id, {
        nome: form.nome,
        classe: form.classe,
        level: Number(form.level) || 0,
        resets: Number(form.resets) || 0,
        master_level: Number(form.master_level) || 0,
        ruud: Number(form.ruud) || 0,
        status_geral: form.status_geral || null,
        santa_group: form.status_geral === 'santa' && form.santa_group ? Number(form.santa_group) : null,
        vip_expira_em: form.vip_expira_em ? new Date(form.vip_expira_em).toISOString() : null,
        account_observacoes: form.account_observacoes || null,
        character_observacoes: form.character_observacoes || null,
      })
      setEditing(false)
      onSaved()
    } catch (err) {
      setSaveError(getErrorMessage(err))
    } finally {
      setSaving(false)
    }
  }

  const vip = formatVipExpiry(row.vip_expira_em)
  const isSantaStatus = form.status_geral === 'santa'

  if (editing) {
    return (
      <form className="drawer-stack drawer-edit-form" onSubmit={handleSave}>
        {saveError && <div className="error-message">{saveError}</div>}

        <div className="drawer-edit-grid">
          <label className="drawer-edit-field">
            <span>Nome</span>
            <input type="text" value={form.nome} onChange={(e) => handleField('nome', e.target.value)} required />
          </label>
          <label className="drawer-edit-field">
            <span>Classe</span>
            <select value={form.classe} onChange={(e) => handleField('classe', e.target.value)}>
              {MEGAMU_CLASSES.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </label>
          <label className="drawer-edit-field drawer-edit-field--full">
            <span>Status</span>
            <select value={form.status_geral} onChange={(e) => handleField('status_geral', e.target.value)}>
              <option value="">Sem status</option>
              <option value="em uso">Em uso</option>
              {farmTypes.map((ft) => (
                <option key={ft} value={`farm - ${ft.toLowerCase()}`}>Farm - {ft}</option>
              ))}
              <option value="up">UP</option>
              <option value="santa">SANTA</option>
            </select>
          </label>
          {isSantaStatus && (
            <label className="drawer-edit-field">
              <span>Grupo SANTA</span>
              <select value={form.santa_group} onChange={(e) => handleField('santa_group', e.target.value)}>
                <option value="">Sem grupo</option>
                {getSantaGroupOptions([row]).map((groupNumber) => (
                  <option key={groupNumber} value={groupNumber}>Grupo {groupNumber}</option>
                ))}
              </select>
            </label>
          )}
          <label className="drawer-edit-field">
            <span>Level</span>
            <input type="number" value={form.level} onChange={(e) => handleField('level', e.target.value)} min="0" />
          </label>
          <label className="drawer-edit-field">
            <span>Resets</span>
            <input type="number" value={form.resets} onChange={(e) => handleField('resets', e.target.value)} min="0" />
          </label>
          <label className="drawer-edit-field">
            <span>Master Level</span>
            <input type="number" value={form.master_level} onChange={(e) => handleField('master_level', e.target.value)} min="0" />
          </label>
          <label className="drawer-edit-field">
            <span>Ruud</span>
            <input type="number" value={form.ruud} onChange={(e) => handleField('ruud', e.target.value)} min="0" />
          </label>
          <label className="drawer-edit-field drawer-edit-field--full">
            <span>VIP expira em</span>
            <input type="datetime-local" value={form.vip_expira_em} onChange={(e) => handleField('vip_expira_em', e.target.value)} />
          </label>
          <label className="drawer-edit-field drawer-edit-field--full">
            <span>Observações da Conta</span>
            <textarea rows={3} value={form.account_observacoes} onChange={(e) => handleField('account_observacoes', e.target.value)} />
          </label>
          <label className="drawer-edit-field drawer-edit-field--full">
            <span>Observações do Personagem</span>
            <textarea rows={3} value={form.character_observacoes} onChange={(e) => handleField('character_observacoes', e.target.value)} />
          </label>
        </div>

        <div className="drawer-edit-actions">
          <button type="button" className="btn btn--ghost" onClick={() => setEditing(false)} disabled={saving}>Cancelar</button>
          <button type="submit" className="btn btn--primary" disabled={saving}>{saving ? 'Salvando...' : 'Salvar'}</button>
        </div>
      </form>
    )
  }

  return (
    <div className="drawer-stack">
      <div className="drawer-edit-toolbar">
        <button type="button" className="btn btn--ghost btn--sm" onClick={() => setEditing(true)}>✏️ Editar</button>
      </div>

      <div className="detail-grid">
        {(row.status_geral ?? '').toLowerCase().trim() === 'santa' && (
          <div>
            <span>Grupo SANTA</span>
            <strong>{row.santa_group ? `Grupo ${row.santa_group}` : 'Sem grupo'}</strong>
          </div>
        )}
        <div>
          <span>Último Ataque em</span>
          <strong>{row.last_attack_at ?? '—'}</strong>
        </div>
        <div>
          <span>Último Ataque por</span>
          <strong>{row.last_attack_by ?? '—'}</strong>
        </div>
        <div>
          <span>Última Morte em</span>
          <strong>{row.last_death_at ?? '—'}</strong>
        </div>
        <div>
          <span>Última Morte por</span>
          <strong>{row.last_death_by ?? '—'}</strong>
        </div>
        <div>
          <span>Guild</span>
          <strong>{row.guild ?? '—'}</strong>
        </div>
        <div>
          <span>Amigos</span>
          <strong>{row.friends ?? '—'}</strong>
        </div>
        <div>
          <span>Bloqueado</span>
          <strong>{formatLocked(row.locked)}</strong>
        </div>
        <div>
          <span>VIP</span>
          <StatusBadge label={vip.label} tone={vip.tone} />
        </div>
        <div>
          <span>Level</span>
          <strong>{row.level}</strong>
        </div>
        <div>
          <span>Reset</span>
          <strong>{row.resets}</strong>
        </div>
        <div>
          <span>Master Level</span>
          <strong>{row.master_level}</strong>
        </div>
        <div>
          <span>Ruud</span>
          <strong>{row.ruud}</strong>
        </div>
      </div>

      {(row.mail_subject || row.mail_date) && (
        <div className="drawer-section">
          <span className="drawer-section__label">Mail</span>
          <p>
            {row.mail_subject ?? '—'}
            {row.mail_date ? ` · ${row.mail_date}` : ''}
          </p>
        </div>
      )}

      <div className="drawer-section">
        <span className="drawer-section__label">Estatísticas</span>
        <div className="detail-grid">
          <div>
            <span>Data</span>
            <strong>{row.statistic_date ?? '—'}</strong>
          </div>
          <div>
            <span>Modo</span>
            <strong>{row.statistic_mode ?? '—'}</strong>
          </div>
          <div>
            <span>Último Level</span>
            <strong>{formatOptionalNumber(row.statistic_last_level)}</strong>
          </div>
          <div>
            <span>Último Reset</span>
            <strong>{formatOptionalNumber(row.statistic_last_reset)}</strong>
          </div>
          <div>
            <span>Offlines</span>
            <strong>{formatOptionalNumber(row.statistic_offline_count)}</strong>
          </div>
        </div>
      </div>

      {row.account_observacoes && (
        <div className="drawer-section">
          <span className="drawer-section__label">Observações da Conta</span>
          <p>{row.account_observacoes}</p>
        </div>
      )}

      {row.character_observacoes && (
        <div className="drawer-section">
          <span className="drawer-section__label">Observações do Personagem</span>
          <p>{row.character_observacoes}</p>
        </div>
      )}
    </div>
  )
}

export function DashboardPage() {
  const { setDrawer } = useAppShell()
  const { farmTypes } = useFarmTypes()
  const [data, setData] = useState<DashboardLive | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [santaGroupError, setSantaGroupError] = useState<string | null>(null)
  const [offattackError, setOffattackError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [savingSantaGroupId, setSavingSantaGroupId] = useState<number | null>(null)
  const [resettingOffattackId, setResettingOffattackId] = useState<number | null>(null)
  const [expiringOffattackId, setExpiringOffattackId] = useState<number | null>(null)
  const [offattackBulkBusy, setOffattackBulkBusy] = useState<'reset' | 'expire' | null>(null)
  const [tickElapsed, setTickElapsed] = useState(0)

  const eventSourceRef = useRef<EventSource | null>(null)
  const isMountedRef = useRef(true)

  const fetchLive = useCallback(async () => {
    try {
      const result = await api.getDashboardLive()
      if (isMountedRef.current) {
        setData(result)
        setTickElapsed(0)
        setError(null)
      }
    } catch (fetchError) {
      if (isMountedRef.current) {
        setError(getErrorMessage(fetchError))
      }
    } finally {
      if (isMountedRef.current) {
        setLoading(false)
      }
    }
  }, [])

  useEffect(() => {
    isMountedRef.current = true

    // Fetch REST inicial para dados imediatos
    void fetchLive()

    // Tick counter para countdown de off-attack
    const tickInterval = setInterval(() => {
      if (isMountedRef.current) {
        setTickElapsed((prev) => prev + 1)
      }
    }, 1000)

    // Fallback de polling REST: garante atualização mesmo se o SSE for
    // bufferizado/cortado pelo proxy (ex.: Railway). Roda a cada 10s.
    const pollInterval = setInterval(() => {
      if (isMountedRef.current) void fetchLive()
    }, 10000)

    // SSE — tempo real
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null

    async function connectSSE() {
      let sseUrl = `${API_BASE_URL}/dashboard/live/stream`

      // Sempre usar token via query param: o EventSource não envia cookies
      // mesmo em same-origin de forma confiável (varia por browser/proxy),
      // e em produção atrás do Railway o cookie pode não chegar ao endpoint.
      try {
        const result = await api.getSseToken()
        sseUrl += `?token=${encodeURIComponent(result.token)}`
      } catch {
        if (isMountedRef.current) reconnectTimer = setTimeout(connectSSE, 3000)
        return
      }

      const es = new EventSource(sseUrl)
      eventSourceRef.current = es

      es.onmessage = (event) => {
        if (!isMountedRef.current) return
        try {
          const parsed = JSON.parse(event.data) as DashboardLive
          setData(parsed)
          setTickElapsed(0)
          setError(null)
          setLoading(false)
        } catch {
          // ignore parse errors
        }
      }

      es.onerror = () => {
        es.close()
        if (isMountedRef.current) {
          reconnectTimer = setTimeout(() => { void connectSSE() }, 3000)
        }
      }
    }

    void connectSSE()

    return () => {
      isMountedRef.current = false
      clearInterval(tickInterval)
      clearInterval(pollInterval)
      if (reconnectTimer) clearTimeout(reconnectTimer)
      if (eventSourceRef.current) {
        eventSourceRef.current.close()
        eventSourceRef.current = null
      }
    }
  }, [fetchLive])

  function openCharacterDrawer(row: DashboardLiveRow) {
    const rowId = String(row.character_id)

    if (selectedId === rowId) {
      setSelectedId(null)
      setDrawer(null)

      setTimeout(() => {
        setSelectedId(rowId)
        showDrawer(row)
      }, 0)

      return
    }

    setSelectedId(rowId)
    showDrawer(row)
  }

  function showDrawer(row: DashboardLiveRow) {
    setDrawer({
      title: row.nome,
      subtitle: `${row.login} · ${row.classe}`,
      content: <DrawerContent row={row} farmTypes={farmTypes} onSaved={() => void fetchLive()} />,
    })
  }

  async function handleSantaGroupChange(row: DashboardLiveRow, value: string) {
    const nextGroup = value ? Number(value) : null
    if (nextGroup === getSantaGroupNumber(row)) {
      return
    }

    setSavingSantaGroupId(row.character_id)
    setSantaGroupError(null)
    try {
      await api.updateCharacterRegistry(row.character_id, { santa_group: nextGroup })
      await fetchLive()
    } catch (err) {
      setSantaGroupError(getErrorMessage(err))
    } finally {
      setSavingSantaGroupId(null)
    }
  }

  async function handleOffattackReset(row: DashboardLiveRow) {
    if (!row.account_id) return
    if (!window.confirm(`Resetar o offattack de ${row.nome} (${row.login})? O timer volta ao tempo cheio.`)) {
      return
    }
    setResettingOffattackId(row.account_id)
    setOffattackError(null)
    try {
      await api.startOffAttack(row.account_id)
      await fetchLive()
    } catch (err) {
      setOffattackError(getErrorMessage(err))
    } finally {
      setResettingOffattackId(null)
    }
  }

  async function handleOffattackExpire(row: DashboardLiveRow) {
    if (!row.account_id) return
    if (!window.confirm(`Marcar o offattack de ${row.nome} (${row.login}) como expirado? O agente vai relogar a conta.`)) {
      return
    }
    setExpiringOffattackId(row.account_id)
    setOffattackError(null)
    try {
      await api.expireOffAttack(row.account_id)
      await fetchLive()
    } catch (err) {
      setOffattackError(getErrorMessage(err))
    } finally {
      setExpiringOffattackId(null)
    }
  }

  async function handleOffattackResetAll() {
    if (!window.confirm('Resetar o offattack de TODAS as contas com sessão ativa? Os timers voltam ao tempo cheio.')) {
      return
    }
    setOffattackBulkBusy('reset')
    setOffattackError(null)
    try {
      await api.resetAllOffAttacks()
      await fetchLive()
    } catch (err) {
      setOffattackError(getErrorMessage(err))
    } finally {
      setOffattackBulkBusy(null)
    }
  }

  async function handleOffattackExpireAll() {
    if (!window.confirm('Marcar o offattack de TODAS as contas como expirado? O agente vai relogar todas.')) {
      return
    }
    setOffattackBulkBusy('expire')
    setOffattackError(null)
    try {
      await api.expireAllOffAttacks()
      await fetchLive()
    } catch (err) {
      setOffattackError(getErrorMessage(err))
    } finally {
      setOffattackBulkBusy(null)
    }
  }

  function renderOffattackCell(row: DashboardLiveRow) {
    let status: ReactNode
    if (!row.offattack_active) {
      status = <span className="text-muted">—</span>
    } else if (row.offattack_status === 'active' && row.offattack_remaining != null) {
      const remaining = Math.max(0, row.offattack_remaining - tickElapsed)
      const tone = getCountdownTone(remaining, row.offattack_duration_hours ?? 12)
      status = <span className={`offattack-countdown offattack-countdown--${tone}`}>{formatCountdown(remaining)}</span>
    } else {
      const st = getOffAttackStatusLabel(row.offattack_status ?? '')
      status = <StatusBadge label={st.label} tone={st.tone} />
    }
    if (!row.account_id) return status
    return (
      <span className="offattack-cell">
        {status}
        <button
          type="button"
          className="btn btn--ghost btn--sm"
          title="Resetar offattack (reinicia o timer)"
          disabled={resettingOffattackId === row.account_id}
          onClick={(event) => {
            event.stopPropagation()
            void handleOffattackReset(row)
          }}
          onMouseDown={(event) => event.stopPropagation()}
        >
          {resettingOffattackId === row.account_id ? '…' : '↻'}
        </button>
        <button
          type="button"
          className="btn btn--ghost btn--sm"
          title="Marcar offattack como expirado (agente reloga)"
          disabled={expiringOffattackId === row.account_id}
          onClick={(event) => {
            event.stopPropagation()
            void handleOffattackExpire(row)
          }}
          onMouseDown={(event) => event.stopPropagation()}
        >
          {expiringOffattackId === row.account_id ? '…' : '⌛'}
        </button>
      </span>
    )
  }

  const rows = data?.rows ?? EMPTY_DASHBOARD_ROWS
  const onlineCount = rows.filter((r) => r.online === true).length
  const groups = useMemo(() => groupRowsByCategory(rows), [rows])
  const santaGroups = useMemo(() => groupSantaRows(groups.santa), [groups.santa])
  const santaGroupCounts = useMemo(() => getSantaGroupCounts(groups.santa), [groups.santa])
  const santaGroupOptions = useMemo(() => getSantaGroupOptions(groups.santa), [groups.santa])

  const baseColumns: DataTableColumn<DashboardLiveRow>[] = [
    { id: 'personagem', header: 'Personagem', render: (row) => <strong>{row.nome}</strong> },
    { id: 'login', header: 'Login', render: (row) => row.login },
    {
      id: 'online',
      header: 'Online',
      render: (row) => {
        if (row.online === true) return <StatusBadge label="Online" tone="success" />
        if (row.online === false) return <StatusBadge label="Offline" tone="danger" />
        return <StatusBadge label="—" tone="neutral" />
      },
    },
    { id: 'servidor', header: 'Servidor', render: (row) => row.server ?? '—' },
    { id: 'mapa', header: 'Mapa', render: (row) => row.map_name ?? '—' },
    { id: 'coordenada', header: 'Coordenada', render: (row) => row.coordinate ?? '—' },
    { id: 'level', header: 'Level', render: (row) => row.level },
    { id: 'reset', header: 'Reset', render: (row) => row.resets },
    {
      id: 'vip',
      header: 'VIP',
      render: (row) => {
        const vip = formatVipExpiry(row.vip_expira_em)
        return <StatusBadge label={vip.label} tone={vip.tone} />
      },
    },
    {
      id: 'offattack',
      header: 'Off Attack',
      width: '175px',
      render: renderOffattackCell,
    },
  ]

  const santaColumns: DataTableColumn<DashboardLiveRow>[] = [
    {
      id: 'grupo',
      header: 'Grupo',
      width: '150px',
      render: (row) => {
        const currentGroup = getSantaGroupNumber(row)
        return (
          <select
            className="dashboard-santa-group-select"
            value={currentGroup ?? ''}
            disabled={savingSantaGroupId === row.character_id}
            onClick={(event) => event.stopPropagation()}
            onMouseDown={(event) => event.stopPropagation()}
            onKeyDown={(event) => event.stopPropagation()}
            onChange={(event) => { void handleSantaGroupChange(row, event.currentTarget.value) }}
          >
            <option value="">Sem grupo</option>
            {santaGroupOptions.map((groupNumber) => {
              const count = santaGroupCounts.get(groupNumber) ?? 0
              const isFull = count >= SANTA_GROUP_SIZE && currentGroup !== groupNumber
              return (
                <option key={groupNumber} value={groupNumber} disabled={isFull}>
                  Grupo {groupNumber}{isFull ? ' (cheio)' : ''}
                </option>
              )
            })}
          </select>
        )
      },
    },
    ...baseColumns,
  ]

  const farmColumns: DataTableColumn<DashboardLiveRow>[] = [
    { id: 'personagem', header: 'Personagem', render: (row) => <strong>{row.nome}</strong> },
    { id: 'tipo', header: 'Tipo', render: (row) => extractFarmType(row.status_geral) },
    { id: 'login', header: 'Login', render: (row) => row.login },
    {
      id: 'online',
      header: 'Online',
      render: (row) => {
        if (row.online === true) return <StatusBadge label="Online" tone="success" />
        if (row.online === false) return <StatusBadge label="Offline" tone="danger" />
        return <StatusBadge label="—" tone="neutral" />
      },
    },
    { id: 'servidor', header: 'Servidor', render: (row) => row.server ?? '—' },
    { id: 'mapa', header: 'Mapa', render: (row) => row.map_name ?? '—' },
    { id: 'coordenada', header: 'Coordenada', render: (row) => row.coordinate ?? '—' },
    { id: 'level', header: 'Level', render: (row) => row.level },
    { id: 'reset', header: 'Reset', render: (row) => row.resets },
    {
      id: 'vip',
      header: 'VIP',
      render: (row) => {
        const vip = formatVipExpiry(row.vip_expira_em)
        return <StatusBadge label={vip.label} tone={vip.tone} />
      },
    },
    {
      id: 'offattack',
      header: 'Off Attack',
      width: '175px',
      render: renderOffattackCell,
    },
  ]

  const sections: { key: string; label: string; icon: string; rows: DashboardLiveRow[]; columns: DataTableColumn<DashboardLiveRow>[] }[] = [
    { key: 'farm', label: 'Farm', icon: '🌾', rows: groups.farm, columns: farmColumns },
    { key: 'up', label: 'UP', icon: '⬆️', rows: groups.up, columns: baseColumns },
    { key: 'santa', label: 'SANTA', icon: '🎄', rows: groups.santa, columns: santaColumns },
    { key: 'outros', label: 'Outros', icon: '📋', rows: groups.outros, columns: baseColumns },
  ]

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="Painel operacional"
        title="Dashboard"
        description="Visão em tempo real de todos os personagens sincronizados com o MEGAMU."
        actions={
          <div className="dashboard-status-strip">
            <span className={`dashboard-status-chip ${isAgentOnline(data, tickElapsed) ? 'dashboard-status-chip--ok' : 'dashboard-status-chip--warn'}`}>
              <span className={isAgentOnline(data, tickElapsed) ? 'dot' : 'dot dot--off'} />
              {formatAgentStatus(data, tickElapsed)}
            </span>
            <span className="dashboard-status-chip">
              {formatConfigStatus(data, tickElapsed)}
            </span>
            <span className={`dashboard-status-chip ${data?.cache_status === 'stale' ? 'dashboard-status-chip--warn' : ''}`}>
              {formatDashboardStatus(data, tickElapsed)}
            </span>
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              disabled={offattackBulkBusy !== null}
              onClick={() => void handleOffattackResetAll()}
            >
              {offattackBulkBusy === 'reset' ? 'Resetando…' : '↻ Resetar todos offattacks'}
            </button>
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              disabled={offattackBulkBusy !== null}
              onClick={() => void handleOffattackExpireAll()}
            >
              {offattackBulkBusy === 'expire' ? 'Expirando…' : '⌛ Expirar todos offattacks'}
            </button>
          </div>
        }
      />

      {error && <div className="error-message">{error}</div>}
      {santaGroupError && <div className="error-message">{santaGroupError}</div>}
      {offattackError && <div className="error-message">{offattackError}</div>}
      {data?.megamu_error && <div className="error-message">{data.megamu_error}</div>}

      <section className="metric-grid">
        <MetricCard
          label="Total cadastrados"
          value={rows.length}
          hint="Personagens sincronizados no sistema."
        />
        <MetricCard
          label="Online agora"
          value={onlineCount}
          hint="Com sinal ativo no servidor."
          tone="accent"
        />
        <MetricCard
          label="Farm"
          value={groups.farm.length}
          hint="Personagens em farm."
        />
        <MetricCard
          label="UP"
          value={groups.up.length}
          hint="Personagens em UP."
        />
      </section>

      {loading && rows.length === 0 && (
        <section className="surface">
          <DataTable
            columns={baseColumns}
            rows={[]}
            getRowId={(row) => String(row.character_id)}
            emptyTitle="Carregando..."
            emptyDescription="Buscando dados do MEGAMU..."
          />
        </section>
      )}

      {sections.map((section) =>
        section.rows.length > 0 ? (
          <section key={section.key} className="dashboard-category-section">
            <h3 className="dashboard-category-title">{section.icon} {section.label} <span className="dashboard-category-count">{section.rows.length}</span></h3>
            {section.key === 'santa' ? (
              <div className="dashboard-santa-groups">
                {santaGroups.map((group) => (
                  <div key={group.key} className="dashboard-santa-group">
                    <div className="dashboard-santa-group__header">
                      <span>{group.label}</span>
                      <span>
                        {group.groupNumber == null
                          ? `${group.rows.length} sem grupo`
                          : `${group.rows.length}/${SANTA_GROUP_SIZE} personagens`}
                      </span>
                    </div>
                    <DataTable
                      columns={section.columns}
                      rows={group.rows}
                      getRowId={(row) => String(row.character_id)}
                      onRowClick={openCharacterDrawer}
                      selectedRowId={selectedId}
                      emptyTitle="Sem personagens"
                      emptyDescription="Nenhum personagem nesta categoria."
                    />
                  </div>
                ))}
              </div>
            ) : (
              <div className="surface">
                <DataTable
                  columns={section.columns}
                  rows={section.rows}
                  getRowId={(row) => String(row.character_id)}
                  onRowClick={openCharacterDrawer}
                  selectedRowId={selectedId}
                  emptyTitle="Sem personagens"
                  emptyDescription="Nenhum personagem nesta categoria."
                />
              </div>
            )}
          </section>
        ) : null,
      )}

      {!loading && rows.length === 0 && (
        <section className="surface">
          <DataTable
            columns={baseColumns}
            rows={[]}
            getRowId={(row) => String(row.character_id)}
            emptyTitle="Sem personagens"
            emptyDescription="Nenhum personagem encontrado. Verifique se há contas cadastradas e o MEGAMU está acessível."
          />
        </section>
      )}
    </div>
  )
}
