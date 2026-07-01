import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { PageHeader } from '../components/PageHeader'
import { StatusBadge } from '../components/StatusBadge'
import { api } from '../lib/api'
import type { BossLogEntry } from '../types/api'

/* ── Boss definitions ── */

interface BossConfig {
  key: string
  label: string
  defaultRespawnHours: number
}

const BOSSES: BossConfig[] = [
  { key: 'Lord Silvester', label: 'Lord Silvester', defaultRespawnHours: 90 },
  { key: 'Core Magriffy', label: 'Core Magriffy', defaultRespawnHours: 100 },
  { key: 'Selupan', label: 'Selupan', defaultRespawnHours: 34 },
  { key: 'Nightmare', label: 'Nightmare', defaultRespawnHours: 40 },
  { key: 'Nix', label: 'Nix', defaultRespawnHours: 130 },
  { key: 'Lord of Ferea', label: 'Lord of Ferea', defaultRespawnHours: 82 },
  { key: 'God of Darkness', label: 'God of Darkness', defaultRespawnHours: 72 },
]

const BOSS_MAP = new Map(BOSSES.map((b) => [b.key, b]))

/* ── localStorage helpers ── */

const STORAGE_RESPAWN = 'megamu.boss-log.respawn'

function loadRespawnConfig(): Record<string, number> {
  try {
    const raw = localStorage.getItem(STORAGE_RESPAWN)
    return raw ? (JSON.parse(raw) as Record<string, number>) : {}
  } catch {
    return {}
  }
}

function saveRespawnConfig(config: Record<string, number>) {
  localStorage.setItem(STORAGE_RESPAWN, JSON.stringify(config))
}

function getRespawnHours(bossKey: string, overrides: Record<string, number>): number {
  if (overrides[bossKey] !== undefined) return overrides[bossKey]
  return BOSS_MAP.get(bossKey)?.defaultRespawnHours ?? 24
}

/* ── Helpers ── */

function formatCountdown(totalSeconds: number): string {
  if (totalSeconds <= 0) return '00:00'
  const d = Math.floor(totalSeconds / 86400)
  const h = Math.floor((totalSeconds % 86400) / 3600)
  const m = Math.floor((totalSeconds % 3600) / 60)
  const s = Math.floor(totalSeconds % 60)
  if (d > 0) return `${d}d ${h}h ${String(m).padStart(2, '0')}m`
  if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m ${String(s).padStart(2, '0')}s`
  return `${String(m).padStart(2, '0')}m ${String(s).padStart(2, '0')}s`
}

function formatDateTime(iso: string): string {
  const d = new Date(iso)
  const day = String(d.getDate()).padStart(2, '0')
  const month = String(d.getMonth() + 1).padStart(2, '0')
  const hours = String(d.getHours()).padStart(2, '0')
  const minutes = String(d.getMinutes()).padStart(2, '0')
  return `${day}/${month} ${hours}:${minutes}`
}

/** Per boss+server: pick the most recent kill and compute countdown. */
interface ServerStatus {
  server: string
  lastKill: BossLogEntry
  respawnAt: Date
  remainSec: number
  ready: boolean
}

type SortMode = 'countdown' | 'server' | 'newest'

/* ── Component ── */

export function BossLogPage() {
  const [entries, setEntries] = useState<BossLogEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [activeTab, setActiveTab] = useState(BOSSES[0].key)
  const [sortMode, setSortMode] = useState<SortMode>('countdown')
  const [now, setNow] = useState(() => Date.now())
  const [respawnOverrides, setRespawnOverrides] = useState<Record<string, number>>(loadRespawnConfig)
  const [editingRespawn, setEditingRespawn] = useState(false)
  const [respawnHoursInput, setRespawnHoursInput] = useState('')
  const [respawnMinutesInput, setRespawnMinutesInput] = useState('')

  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null)

  // Tick every second
  useEffect(() => {
    timerRef.current = setInterval(() => setNow(Date.now()), 1000)
    return () => {
      if (timerRef.current) clearInterval(timerRef.current)
    }
  }, [])

  // Fetch boss log from backend
  const fetchData = useCallback((showLoading = true) => {
    if (showLoading) setLoading(true)
    setError(null)
    api
      .getBossLog()
      .then((data) => {
        setEntries(data.entries)
      })
      .catch((err) => {
        setError(err.message || 'Erro ao carregar')
      })
      .finally(() => {
        setLoading(false)
      })
  }, [])

  useEffect(() => {
    const timeout = setTimeout(() => fetchData(false), 0)
    // Auto-refresh every 5 minutes
    const interval = setInterval(fetchData, 5 * 60 * 1000)
    return () => {
      clearTimeout(timeout)
      clearInterval(interval)
    }
  }, [fetchData])

  // Current respawn hours for active boss
  const currentRespawnHours = getRespawnHours(activeTab, respawnOverrides)

  // Entries grouped: for each boss+server, the most recent kill
  const serverStatuses = useMemo(() => {
    const bossEntries = entries.filter((e) => e.boss === activeTab)
    const byServer = new Map<string, BossLogEntry>()

    for (const entry of bossEntries) {
      const existing = byServer.get(entry.server)
      if (!existing || new Date(entry.datetime) > new Date(existing.datetime)) {
        byServer.set(entry.server, entry)
      }
    }

    const respawnMs = currentRespawnHours * 60 * 60 * 1000
    const statuses: ServerStatus[] = []

    for (const [server, kill] of byServer) {
      const killedAt = new Date(kill.datetime).getTime()
      const respawnAt = new Date(killedAt + respawnMs)
      const remainMs = respawnAt.getTime() - now
      const remainSec = Math.max(0, Math.ceil(remainMs / 1000))

      statuses.push({
        server,
        lastKill: kill,
        respawnAt,
        remainSec,
        ready: remainSec <= 0,
      })
    }

    // Sort
    switch (sortMode) {
      case 'countdown':
        statuses.sort((a, b) => a.remainSec - b.remainSec)
        break
      case 'server':
        statuses.sort((a, b) => {
          const na = parseInt(a.server.replace(/\D/g, ''), 10)
          const nb = parseInt(b.server.replace(/\D/g, ''), 10)
          if (!isNaN(na) && !isNaN(nb)) return na - nb
          return a.server.localeCompare(b.server)
        })
        break
      case 'newest':
        statuses.sort(
          (a, b) => new Date(b.lastKill.datetime).getTime() - new Date(a.lastKill.datetime).getTime(),
        )
        break
    }

    return statuses
  }, [entries, activeTab, currentRespawnHours, sortMode, now])

  // Count ready bosses per boss type (for tab badges)
  const readyCounts = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const boss of BOSSES) {
      const bossEntries = entries.filter((e) => e.boss === boss.key)
      const byServer = new Map<string, BossLogEntry>()
      for (const entry of bossEntries) {
        const existing = byServer.get(entry.server)
        if (!existing || new Date(entry.datetime) > new Date(existing.datetime)) {
          byServer.set(entry.server, entry)
        }
      }
      const respawnMs = getRespawnHours(boss.key, respawnOverrides) * 60 * 60 * 1000
      let ready = 0
      for (const [, kill] of byServer) {
        const killedAt = new Date(kill.datetime).getTime()
        if (killedAt + respawnMs <= now) ready++
      }
      counts[boss.key] = ready
    }
    return counts
  }, [entries, respawnOverrides, now])

  // All kill entries for the active boss (full log)
  const allBossEntries = useMemo(() => {
    return entries
      .filter((e) => e.boss === activeTab)
      .sort((a, b) => new Date(b.datetime).getTime() - new Date(a.datetime).getTime())
  }, [entries, activeTab])

  function handleRespawnEdit() {
    if (editingRespawn) {
      const h = parseInt(respawnHoursInput, 10) || 0
      const m = parseInt(respawnMinutesInput, 10) || 0
      const total = h + m / 60
      if (total > 0) {
        const next = { ...respawnOverrides, [activeTab]: total }
        setRespawnOverrides(next)
        saveRespawnConfig(next)
      }
      setEditingRespawn(false)
    } else {
      const totalH = currentRespawnHours
      const h = Math.floor(totalH)
      const m = Math.round((totalH - h) * 60)
      setRespawnHoursInput(String(h))
      setRespawnMinutesInput(String(m))
      setEditingRespawn(true)
    }
  }

  function formatRespawnDisplay(hours: number): string {
    const h = Math.floor(hours)
    const m = Math.round((hours - h) * 60)
    return m > 0 ? `${h}h ${m}m` : `${h}h`
  }

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="Controle operacional"
        title="Boss Log"
        description="Dados em tempo real de megamu.net/boss-log, organizados por boss com contagem regressiva de respawn."
      />

      {/* ── Status bar ── */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
        <div className="dashboard-poll-status">
          <span className={loading ? 'dot dot--off' : 'dot'} />
          {loading ? 'Carregando...' : `${entries.length} kills carregadas`}
        </div>
        <button type="button" className="btn btn--sm" onClick={() => fetchData()} disabled={loading}>
          Atualizar
        </button>
        {error && <span className="error-message" style={{ padding: '4px 10px' }}>{error}</span>}
      </div>

      {/* ── Boss Tabs ── */}
      <div className="boss-tabs">
        {BOSSES.map((boss) => {
          const ready = readyCounts[boss.key] ?? 0
          const totalServers = entries.filter((e) => e.boss === boss.key)
            .reduce((acc, e) => { acc.add(e.server); return acc }, new Set<string>()).size

          return (
            <button
              key={boss.key}
              type="button"
              className={activeTab === boss.key ? 'boss-tab boss-tab--active' : 'boss-tab'}
              onClick={() => { setActiveTab(boss.key); setEditingRespawn(false) }}
            >
              <strong>{boss.label}</strong>
              <span>
                {totalServers > 0 ? `${ready} prontos · ${totalServers} sv` : 'sem dados'}
              </span>
            </button>
          )
        })}
      </div>

      {/* ── Controls Row ── */}
      <div className="boss-controls">
        <div className="boss-server-filter">
          <span className="boss-server-filter__label">Respawn:</span>
          {editingRespawn ? (
            <>
              <input
                type="number"
                min="0"
                step="1"
                value={respawnHoursInput}
                onChange={(e) => setRespawnHoursInput(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') handleRespawnEdit() }}
                style={{ width: '55px', padding: '4px 8px', border: '1px solid var(--border)', borderRadius: '4px', background: 'var(--bg)', fontSize: '13px' }}
              />
              <span style={{ fontSize: '12px' }}>h</span>
              <input
                type="number"
                min="0"
                max="59"
                step="1"
                value={respawnMinutesInput}
                onChange={(e) => setRespawnMinutesInput(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') handleRespawnEdit() }}
                style={{ width: '55px', padding: '4px 8px', border: '1px solid var(--border)', borderRadius: '4px', background: 'var(--bg)', fontSize: '13px' }}
              />
              <span style={{ fontSize: '12px' }}>m</span>
              <button type="button" className="btn btn--sm btn--primary" onClick={handleRespawnEdit}>
                Salvar
              </button>
              <button type="button" className="btn btn--sm" onClick={() => setEditingRespawn(false)}>
                Cancelar
              </button>
            </>
          ) : (
            <>
              <strong style={{ color: 'var(--text-h)', fontSize: '13px' }}>{formatRespawnDisplay(currentRespawnHours)}</strong>
              <button type="button" className="btn btn--sm" onClick={handleRespawnEdit}>
                Editar
              </button>
            </>
          )}
        </div>

        <label className="boss-sort">
          <span>Ordenar:</span>
          <select value={sortMode} onChange={(e) => setSortMode(e.target.value as SortMode)}>
            <option value="countdown">Countdown</option>
            <option value="server">Servidor</option>
            <option value="newest">Mais recente</option>
          </select>
        </label>
      </div>

      {/* ── Server Status Table ── */}
      {serverStatuses.length === 0 ? (
        <div className="surface" style={{ textAlign: 'center', padding: '32px 16px' }}>
          <strong style={{ color: 'var(--text-h)' }}>
            {loading ? 'Carregando dados...' : 'Nenhum registro encontrado'}
          </strong>
          <p style={{ fontSize: '13px', marginTop: '4px' }}>
            {loading ? '' : `Nenhum kill de ${BOSS_MAP.get(activeTab)?.label} foi encontrado no log.`}
          </p>
        </div>
      ) : (
        <div className="surface">
          <div className="data-table__wrapper">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Servidor</th>
                  <th>Última kill</th>
                  <th>Jogador</th>
                  <th>Local</th>
                  <th>Respawn em</th>
                  <th>Countdown</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {serverStatuses.map((ss) => (
                  <tr key={ss.server} className="data-table__row">
                    <td>
                      <strong>{ss.server}</strong>
                    </td>
                    <td>{formatDateTime(ss.lastKill.datetime)}</td>
                    <td>{ss.lastKill.player}</td>
                    <td>{ss.lastKill.location}</td>
                    <td>{formatDateTime(ss.respawnAt.toISOString())}</td>
                    {(() => {
                      const totalSec = currentRespawnHours * 3600
                      const nearThreshold = totalSec * 0.1
                      if (ss.ready) {
                        return (
                          <>
                            <td><span className="countdown countdown--ready">NASCEU!</span></td>
                            <td><StatusBadge label="Nasceu!" tone="success" /></td>
                          </>
                        )
                      }
                      if (ss.remainSec <= nearThreshold) {
                        return (
                          <>
                            <td><span className="countdown countdown--warning">{formatCountdown(ss.remainSec)}</span></td>
                            <td><StatusBadge label="Atenção!" tone="warning" /></td>
                          </>
                        )
                      }
                      return (
                        <>
                          <td><span className="countdown countdown--danger">{formatCountdown(ss.remainSec)}</span></td>
                          <td><StatusBadge label="Morto!" tone="danger" /></td>
                        </>
                      )
                    })()}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ── Full Kill Log ── */}
      {allBossEntries.length > 0 && (
        <div className="surface" style={{ marginTop: '8px' }}>
          <div style={{ padding: '0 0 12px', borderBottom: '1px solid var(--border)', marginBottom: '12px' }}>
            <strong style={{ color: 'var(--text-h)', fontSize: '14px' }}>
              Histórico completo — {BOSS_MAP.get(activeTab)?.label}
            </strong>
            <span style={{ fontSize: '12px', marginLeft: '8px', color: 'var(--text)' }}>
              {allBossEntries.length} registros
            </span>
          </div>
          <div className="data-table__wrapper" style={{ maxHeight: '300px', overflowY: 'auto' }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Data/Hora</th>
                  <th>Jogador</th>
                  <th>Servidor</th>
                  <th>Local</th>
                </tr>
              </thead>
              <tbody>
                {allBossEntries.map((entry, i) => (
                  <tr key={`${entry.datetime}-${entry.server}-${i}`} className="data-table__row">
                    <td>{formatDateTime(entry.datetime)}</td>
                    <td>{entry.player}</td>
                    <td>{entry.server}</td>
                    <td>{entry.location}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
