import { useEffect, useMemo, useRef, useState } from 'react'

import { PageHeader } from '../components/PageHeader'
import { api, getErrorMessage } from '../lib/api'
import type { EventRead } from '../types/api'

/* ── Day-of-week helpers ── */
const DAY_NAMES = ['DOM', 'SEG', 'TER', 'QUA', 'QUI', 'SEX', 'SAB'] as const

/* ── Event schedule types ── */

type GameEvent = EventRead
type ScheduledEvent = Exclude<GameEvent, { type: 'respawn' }>
type WeeklyEvent = Extract<GameEvent, { type: 'weekly' }>

/* ── Schedule data (from megamu.net/events.js) ── */

function generateIllusionSchedule(): WeeklyEvent[] {
  const ranks: { day: number; time: string }[][] = [[], [], [], [], []]
  for (let i = 1; i <= 7 * 72; i++) {
    const h = Math.floor((i - 1) / 3) % 24
    const m = ((i - 1) % 3) * 20 + 10
    const day = Math.floor((i - 1) / 72) + 1
    const rank = (i - 1) % 5
    ranks[rank].push({ day, time: `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}` })
  }
  return ranks.map((schedule, i) => ({
    name: `Illusion [Rank ${i + 1}]`,
    type: 'weekly' as const,
    schedule,
  }))
}

function generateIceTempleSchedule(): WeeklyEvent[] {
  const ranks: { day: number; time: string }[][] = [[], [], [], [], []]
  for (let i = 1; i <= 7 * 36; i++) {
    const h = Math.floor(((i - 1) * 40) / 60) % 24
    const m = (((i - 1) * 40) % 60) + 10
    const day = Math.floor(((i - 1) * 40 + 10) / (24 * 60) + 1)
    const rank = ((i + 1) * 2) % 5
    ranks[rank].push({ day, time: `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}` })
  }
  return ranks.map((schedule, i) => ({
    name: `Ice Temple [Rank ${i + 1}]`,
    type: 'weekly' as const,
    schedule,
  }))
}

const FALLBACK_EVENTS: GameEvent[] = [
  ...generateIceTempleSchedule(),
  ...generateIllusionSchedule(),
  { name: 'MEGADROP', type: 'daily', times: ['13:15', '20:00'] },
  { name: 'Blood Castle', type: 'daily', times: ['03:00', '07:00', '11:00', '15:00', '19:00', '22:50'] },
  { name: 'Chaos Castle', type: 'daily', times: ['01:00', '05:00', '09:00', '13:00', '17:00', '20:50'] },
  { name: 'Devil Square', type: 'daily', times: ['01:30', '03:30', '05:30', '07:30', '09:30', '11:30', '13:30', '15:30', '17:30', '19:30', '21:30', '23:30'] },
  { name: 'Moss Merchant', type: 'daily', times: ['02:15', '08:15', '14:15', '20:15'] },
  { name: 'Skeleton King', type: 'daily', times: ['00:05', '04:05', '08:05', '12:05', '16:05', '20:05'] },
  { name: 'Red Dragon', type: 'daily', times: ['00:15', '04:15', '08:15', '12:15', '16:15', '20:15'] },
  { name: 'White Wizard', type: 'daily', times: ['00:50', '04:50', '08:50', '12:50', '16:50', '20:50'] },
  { name: 'Dragão Dourado', type: 'daily', times: ['00:25', '04:25', '08:25', '12:25', '16:25', '20:25'] },
  { name: 'Demons', type: 'daily', times: ['01:25', '05:25', '09:25', '13:25', '17:25', '21:25'] },
  { name: 'Dimens. Mirror', type: 'daily', times: ['00:15', '02:15', '04:15', '06:15', '08:15', '10:15', '12:15', '14:15', '16:15', '18:15', '20:15', '22:15'] },
  { name: 'Acheron Guardian', type: 'daily', times: ['01:00', '14:00', '22:00'] },
  { name: 'Egg Event', type: 'daily', times: ['01:50', '05:50', '09:50', '13:50', '17:50', '21:50'] },
  { name: 'Tesouro Loren', type: 'weekly', schedule: [
    { day: 2, time: '18:00' }, { day: 3, time: '23:00' }, { day: 4, time: '02:00' },
    { day: 5, time: '21:00' }, { day: 6, time: '04:00' }, { day: 7, time: '14:00' },
    { day: 1, time: '23:00' },
  ]},
  { name: 'Tesouro Dung', type: 'weekly', schedule: [
    { day: 7, time: '23:00' }, { day: 1, time: '16:00' },
  ]},
  { name: 'Ataque Zumbi', type: 'daily', times: ['14:45', '22:00'] },
  { name: 'Invocação de Boss', type: 'daily', times: ['23:05'] },
  { name: 'Regis. de Signs', type: 'weekly', schedule: [{ day: 6, time: '20:00' }] },
  { name: 'Castle Siege', type: 'weekly', schedule: [{ day: 7, time: '15:00' }] },
  { name: 'Kundun', type: 'weekly', schedule: [
    { day: 2, time: '16:00' }, { day: 3, time: '04:00' }, { day: 4, time: '23:00' },
    { day: 5, time: '02:00' }, { day: 6, time: '16:00' }, { day: 7, time: '21:00' },
    { day: 1, time: '02:00' },
  ]},
  { name: 'Erohim', type: 'weekly', schedule: [
    { day: 2, time: '23:00' }, { day: 3, time: '14:00' }, { day: 4, time: '04:00' },
    { day: 5, time: '16:00' }, { day: 6, time: '23:00' }, { day: 7, time: '02:00' },
    { day: 1, time: '19:00' },
  ]},
  { name: 'Medusa', type: 'weekly', schedule: [
    { day: 3, time: '21:00' }, { day: 6, time: '21:00' },
    { day: 7, time: '16:00' }, { day: 1, time: '18:00' },
  ]},
  { name: 'Crywolf', type: 'weekly', schedule: [
    { day: 2, time: '21:00' }, { day: 4, time: '21:00' }, { day: 7, time: '18:00' },
  ]},
  { name: 'Quiz MEGAMU', type: 'daily', times: ['02:30', '16:30'] },
  { name: 'Sanguinário', type: 'daily', times: ['00:15'] },
  { name: 'Sanguinário FULL', type: 'daily', times: ['21:15'] },
  { name: 'Sanguinário Sv11', type: 'daily', times: ['00:45'] },
  { name: 'CP Sv1', type: 'daily', times: ['02:45', '09:00', '15:00', '19:05', '23:00'] },
  { name: 'CTF Sv1', type: 'daily', times: ['04:30', '09:30', '15:30', '19:35', '23:30'] },
  { name: 'Golden Evolution', type: 'daily', times: ['00:30', '06:00', '12:30', '16:05', '22:10'] },
  { name: 'Dark Evolution', type: 'daily', times: ['02:45', '10:00', '14:20', '19:20', '23:00'] },
  { name: 'Nars/Uruk', type: 'daily', times: ['02:15', '06:15', '16:15', '20:15'] },
  { name: 'Chaos Invasion', type: 'daily', times: ['14:15', '19:15', '23:15'] },
  { name: 'Chickens Escape', type: 'weekly', schedule: [
    { day: 2, time: '07:55' }, { day: 2, time: '17:20' },
    { day: 3, time: '01:00' }, { day: 3, time: '13:00' },
    { day: 4, time: '10:30' }, { day: 4, time: '20:35' },
    { day: 5, time: '16:40' }, { day: 5, time: '23:50' },
    { day: 6, time: '02:50' }, { day: 6, time: '19:55' },
    { day: 7, time: '09:30' }, { day: 7, time: '16:10' },
    { day: 1, time: '12:00' }, { day: 1, time: '19:40' },
  ]},
  { name: 'Lost Horse', type: 'weekly', schedule: [
    { day: 2, time: '23:50' }, { day: 3, time: '17:00' },
    { day: 4, time: '14:00' }, { day: 5, time: '09:00' },
    { day: 6, time: '03:00' }, { day: 7, time: '01:00' },
    { day: 1, time: '20:35' },
  ]},
  { name: 'Battle Royale', type: 'daily', times: ['03:55', '07:55', '11:55', '15:55', '19:55', '23:55'] },
  { name: 'General PvP', type: 'daily', times: ['01:20', '09:15', '18:20', '22:40'] },
  // Boss respawns (informative only)
  { name: 'Selupan', type: 'respawn', respawn: '34h Respawn' },
  { name: 'Nightmare', type: 'respawn', respawn: '40h Respawn' },
  { name: 'Nix', type: 'respawn', respawn: '130h Respawn' },
  { name: 'Core Magriffy', type: 'respawn', respawn: '100h Respawn' },
  { name: 'Lord Ferea', type: 'respawn', respawn: '82h Respawn' },
  { name: 'Lord Silvester', type: 'respawn', respawn: '90h Respawn' },
]

/* ── Helpers ── */

const MS_PER_HOUR = 60 * 60 * 1000
const MS_PER_DAY = 24 * MS_PER_HOUR
const DEFAULT_SERVER_UTC_OFFSET_HOURS = -3

function parseTime(timeStr: string): [number, number] {
  const [hour, minute] = timeStr.split(':').map(Number)
  return [hour, minute]
}

function toServerClock(nowMs: number, offsetHours: number): Date {
  return new Date(nowMs + offsetHours * MS_PER_HOUR)
}

function makeInstantFromServerParts(
  year: number,
  month: number,
  date: number,
  hour: number,
  minute: number,
  offsetHours: number,
): Date {
  return new Date(Date.UTC(year, month, date, hour - offsetHours, minute, 0, 0))
}

function getNextDaily(timeStr: string, now: Date, offsetHours: number): Date {
  const [hour, minute] = parseTime(timeStr)
  const serverNow = toServerClock(now.getTime(), offsetHours)
  let candidate = makeInstantFromServerParts(
    serverNow.getUTCFullYear(),
    serverNow.getUTCMonth(),
    serverNow.getUTCDate(),
    hour,
    minute,
    offsetHours,
  )

  if (candidate <= now) {
    candidate = new Date(candidate.getTime() + MS_PER_DAY)
  }

  return candidate
}

function getNextWeekly(dayOfWeek: number, timeStr: string, now: Date, offsetHours: number): Date {
  const jsDay = dayOfWeek === 1 ? 0 : dayOfWeek - 1
  const [hour, minute] = parseTime(timeStr)
  const serverNow = toServerClock(now.getTime(), offsetHours)
  const currentDay = serverNow.getUTCDay()
  let daysAhead = jsDay - currentDay
  if (daysAhead < 0) daysAhead += 7

  let candidate = makeInstantFromServerParts(
    serverNow.getUTCFullYear(),
    serverNow.getUTCMonth(),
    serverNow.getUTCDate() + daysAhead,
    hour,
    minute,
    offsetHours,
  )

  if (candidate <= now) {
    candidate = new Date(candidate.getTime() + 7 * MS_PER_DAY)
  }

  return candidate
}

function getNextOccurrence(event: GameEvent, now: Date, offsetHours: number): Date | null {
  if (event.type === 'respawn') return null

  if (event.type === 'daily') {
    let nearest: Date | null = null
    for (const t of event.times) {
      const next = getNextDaily(t, now, offsetHours)
      if (!nearest || next < nearest) nearest = next
    }
    return nearest
  }

  // weekly
  let nearest: Date | null = null
  for (const { day, time } of event.schedule) {
    const next = getNextWeekly(day, time, now, offsetHours)
    if (!nearest || next < nearest) nearest = next
  }
  return nearest
}

function formatCountdown(ms: number): string {
  if (ms <= 0) return 'Agora!'
  const totalSec = Math.floor(ms / 1000)
  const d = Math.floor(totalSec / 86400)
  const h = Math.floor((totalSec % 86400) / 3600)
  const m = Math.floor((totalSec % 3600) / 60)
  const s = totalSec % 60
  if (d > 0) return `${d}d ${h}h ${String(m).padStart(2, '0')}m`
  if (h > 0) return `${h}h ${String(m).padStart(2, '0')}m ${String(s).padStart(2, '0')}s`
  return `${String(m).padStart(2, '0')}m ${String(s).padStart(2, '0')}s`
}

function formatServerTime(value: Date, offsetHours: number): string {
  const serverDate = toServerClock(value.getTime(), offsetHours)
  const hour = String(serverDate.getUTCHours()).padStart(2, '0')
  const minute = String(serverDate.getUTCMinutes()).padStart(2, '0')
  return `${hour}:${minute}`
}

function formatServerDay(value: Date, offsetHours: number): string {
  const serverDate = toServerClock(value.getTime(), offsetHours)
  return DAY_NAMES[serverDate.getUTCDay()]
}

function formatUtcOffset(offsetHours: number): string {
  return `UTC${offsetHours >= 0 ? '+' : ''}${offsetHours}`
}

function isScheduledEvent(event: GameEvent): event is ScheduledEvent {
  return event.type !== 'respawn'
}

function isTimePassedForFilter(
  timeStr: string,
  filterDay: number,
  now: Date,
  offsetHours: number,
): boolean {
  const jsFilterDay = filterDay === 1 ? 0 : filterDay - 1  // 0=Dom..6=Sab
  const serverNow = toServerClock(now.getTime(), offsetHours)
  const dayOffset = jsFilterDay - serverNow.getUTCDay()
  if (dayOffset > 0) return false  // filter day hasn't arrived yet
  const [hour, minute] = parseTime(timeStr)
  const candidate = makeInstantFromServerParts(
    serverNow.getUTCFullYear(),
    serverNow.getUTCMonth(),
    serverNow.getUTCDate() + dayOffset,
    hour,
    minute,
    offsetHours,
  )
  return candidate.getTime() < now.getTime()
}

/**
 * Filter values:
 *   'all'     = show everything
 *   2..7,1    = day of week (2=SEG..7=SAB, 1=DOM)  shows daily + weekly for that day
 */
type Filter = 'all' | number

const FILTER_OPTIONS: { value: Filter; label: string }[] = [
  { value: 'all',    label: 'Todos' },
  { value: 2,        label: 'SEG' },
  { value: 3,        label: 'TER' },
  { value: 4,        label: 'QUA' },
  { value: 5,        label: 'QUI' },
  { value: 6,        label: 'SEX' },
  { value: 7,        label: 'SAB' },
  { value: 1,        label: 'DOM' },
]

/* ── Component ── */

export function EventsPage() {
  const [now, setNow] = useState(() => Date.now())
  const [filter, setFilter] = useState<Filter>('all')
  const [search, setSearch] = useState('')
  const [events, setEvents] = useState<GameEvent[]>(FALLBACK_EVENTS)
  const [serverUtcOffsetHours, setServerUtcOffsetHours] = useState(DEFAULT_SERVER_UTC_OFFSET_HOURS)
  const [clockOffsetMs, setClockOffsetMs] = useState(0)
  const [eventsError, setEventsError] = useState<string | null>(null)
  const [eventsSyncedAt, setEventsSyncedAt] = useState<string | null>(null)
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null)

  useEffect(() => {
    setNow(Date.now() + clockOffsetMs)
    timerRef.current = setInterval(() => setNow(Date.now() + clockOffsetMs), 1000)
    return () => {
      if (timerRef.current) clearInterval(timerRef.current)
    }
  }, [clockOffsetMs])

  useEffect(() => {
    let cancelled = false

    api.getEventsSchedule()
      .then((payload) => {
        if (cancelled) return
        const nextClockOffsetMs = Date.parse(payload.server_now) - Date.now()
        setEvents(payload.events)
        setServerUtcOffsetHours(payload.server_utc_offset_hours)
        setClockOffsetMs(nextClockOffsetMs)
        setNow(Date.now() + nextClockOffsetMs)
        setEventsSyncedAt(payload.synced_at)
        setEventsError(null)
      })
      .catch((error) => {
        if (cancelled) return
        setEvents(FALLBACK_EVENTS)
        setEventsError(getErrorMessage(error))
      })

    return () => {
      cancelled = true
    }
  }, [])

  const nowDate = useMemo(() => new Date(now), [now])

  // Exclude respawn events
  const activeEvents = useMemo(() => events.filter(isScheduledEvent), [events])

  // Compute next occurrence for each event
  const eventsWithNext = useMemo(() => {
    return activeEvents.map((event) => {
      const next = getNextOccurrence(event, nowDate, serverUtcOffsetHours)
      const remainMs = next ? next.getTime() - now : null
      return { event, next, remainMs }
    })
  }, [activeEvents, nowDate, now, serverUtcOffsetHours])

  // Determine active day filter (number or 0)
  const activeDay = typeof filter === 'number' ? filter : 0

  // Filter (keep original array order)
  const filtered = useMemo(() => {
    let list = eventsWithNext
    if (typeof filter === 'number') {
      list = list.filter((e) => {
        if (e.event.type === 'daily') return true
        return e.event.schedule.some((s) => s.day === filter)
      })
    }
    if (search.trim()) {
      const q = search.trim().toLowerCase()
      list = list.filter((e) => e.event.name.toLowerCase().includes(q))
    }
    return list
  }, [eventsWithNext, filter, search])

  // Upcoming events (next 6)
  const upcoming = useMemo(() => {
    return eventsWithNext
      .filter((e) => e.remainMs !== null && e.remainMs > 0)
      .sort((a, b) => a.remainMs! - b.remainMs!)
      .slice(0, 6)
  }, [eventsWithNext])

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="Agenda do servidor"
        title="Eventos"
        description={`Horarios sincronizados com o Dashboard MEGAMU (${formatUtcOffset(serverUtcOffsetHours)}).`}
      />

      {eventsError && (
        <div className="error-message">
          Agenda oficial indisponivel; usando fallback local. {eventsError}
        </div>
      )}

      {eventsSyncedAt && !eventsError && (
        <div style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
          Agenda oficial sincronizada em {new Date(eventsSyncedAt).toLocaleString('pt-BR')}.
        </div>
      )}

      {/* ── Upcoming Events ── */}
      {upcoming.length > 0 && (
        <div className="metric-grid">
          {upcoming.map((u) => (
            <div key={u.event.name} className="metric-card">
              <span className="metric-card__label">{u.event.name}</span>
              <span className="metric-card__value" style={{ fontSize: '18px' }}>
                {formatCountdown(u.remainMs!)}
              </span>
              <span className="metric-card__hint">
                {formatServerTime(u.next!, serverUtcOffsetHours)}
                {u.event.type === 'weekly' && ` · ${formatServerDay(u.next!, serverUtcOffsetHours)}`}
              </span>
            </div>
          ))}
        </div>
      )}

      {/* ── Controls ── */}
      <div className="boss-controls">
        <div className="boss-server-filter">
          {FILTER_OPTIONS.map((opt) => (
            <button
              key={String(opt.value)}
              type="button"
              className={filter === opt.value ? 'btn btn--sm btn--primary' : 'btn btn--sm btn--secondary'}
              onClick={() => setFilter(opt.value)}
            >
              {opt.label}
            </button>
          ))}
        </div>
        <input
          type="text"
          placeholder="Buscar evento..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{ padding: '4px 10px', border: '1px solid var(--border)', borderRadius: '4px', background: 'var(--bg)', fontSize: '13px', width: '180px' }}
        />
      </div>

      {/* ── Events Table ── */}
      <div className="surface">
        <div className="data-table__wrapper">
          <table className="data-table">
            <colgroup>
              <col style={{ width: '180px' }} />
              <col />
              <col style={{ width: '110px' }} />
              <col style={{ width: '110px' }} />
            </colgroup>
            <thead>
              <tr>
                <th>Evento</th>
                <th>Horários</th>
                <th>Próximo</th>
                <th>Countdown</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((row) => (
                <tr key={row.event.name} className="data-table__row">
                  <td>
                    <strong>{row.event.name}</strong>
                  </td>
                  <td style={{ whiteSpace: 'normal', fontSize: '12px' }}>
                    {row.event.type === 'daily' && (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px' }}>
                        {row.event.times.map((t) => {
                          const passed = typeof filter === 'number' && isTimePassedForFilter(t, filter, nowDate, serverUtcOffsetHours)
                          return (
                            <span key={t} className="event-time-tag" style={passed ? { color: '#ef4444', background: 'rgba(239,68,68,0.1)' } : undefined}>{t}</span>
                          )
                        })}
                      </div>
                    )}
                    {row.event.type === 'weekly' && (
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px' }}>
                        {(activeDay !== 0
                          ? row.event.schedule.filter((s) => s.day === activeDay)
                          : row.event.schedule
                        ).map((s, i) => {
                          const passed = typeof filter === 'number' && isTimePassedForFilter(s.time, filter, nowDate, serverUtcOffsetHours)
                          return (
                            <span key={i} className="event-time-tag event-time-tag--weekly" style={passed ? { color: '#ef4444', background: 'rgba(239,68,68,0.1)' } : undefined}>
                              {DAY_NAMES[s.day - 1]} {s.time}
                            </span>
                          )
                        })}
                      </div>
                    )}
                  </td>
                  <td>
                    {row.next ? (
                      <span>
                        {formatServerTime(row.next, serverUtcOffsetHours)}
                        {row.event.type === 'weekly' && ` ${formatServerDay(row.next, serverUtcOffsetHours)}`}
                      </span>
                    ) : (
                      <span style={{ color: 'var(--text)', fontSize: '12px' }}>—</span>
                    )}
                  </td>
                  <td>
                    {row.remainMs !== null ? (
                      <span className={row.remainMs <= 300000 ? 'countdown countdown--ready' : 'countdown'}>
                        {formatCountdown(row.remainMs)}
                      </span>
                    ) : (
                      <span style={{ color: 'var(--text)', fontSize: '12px' }}>—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
