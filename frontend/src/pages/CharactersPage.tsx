import { useCallback, useEffect, useState, type FormEvent } from 'react'

import { DataTable } from '../components/DataTable'
import { MetricCard } from '../components/MetricCard'
import { PageHeader } from '../components/PageHeader'
import { useAppShell } from '../components/useAppShell'
import { useFarmTypes } from '../hooks/useFarmTypes'
import { api, getErrorMessage } from '../lib/api'
import type { CharacterRegistry, CharacterRegistryPayload, CharacterRegistrySyncResult } from '../types/api'

const MEGAMU_CLASSES = [
  'Dark Lord',
  'Slayer',
  'Blade Knight',
  'Soul Master',
  'Elf',
  'Magic Gladiator',
  'Rage Fighter',
  'Summoner',
  'Grow Lancer',
  'Rune Wizard',
]

const MEGAMU_CLASSES_SET = new Set(MEGAMU_CLASSES)

// Secrets (senha/key/keym) nao sao mais editados aqui: a senha fica no agente
// (DPAPI local) e as keys vem do config.ini via /agent/config. So metadados.
interface RegistryForm {
  login: string
  nome: string
  classe: string
  resets: string
  level: string
  master_level: string
  ruud: string
  status_geral: string
  offattack_duration_hours: string
  character_observacoes: string
  account_observacoes: string
}

function createEmptyForm(): RegistryForm {
  return {
    login: '',
    nome: '',
    classe: '',
    resets: '0',
    level: '1',
    master_level: '0',
    ruud: '0',
    status_geral: 'em uso',
    offattack_duration_hours: '',
    character_observacoes: '',
    account_observacoes: '',
  }
}

function normalizeOptional(value: string) {
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : null
}

function CharacterEditDrawer({
  record,
  farmTypes,
  onSaved,
  onCancel,
}: {
  record: CharacterRegistry
  farmTypes: string[]
  onSaved: () => void
  onCancel: () => void
}) {
  const [form, setForm] = useState<RegistryForm>({
    login: record.login,
    nome: record.nome,
    classe: record.classe,
    resets: String(record.resets),
    level: String(record.level),
    master_level: String(record.master_level),
    ruud: String(record.ruud),
    status_geral: record.status_geral ?? '',
    offattack_duration_hours: record.offattack_duration_hours != null ? String(record.offattack_duration_hours) : '',
    character_observacoes: record.character_observacoes ?? '',
    account_observacoes: record.account_observacoes ?? '',
  })
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function handleField(field: keyof RegistryForm, value: string) {
    setForm((prev) => ({ ...prev, [field]: value }))
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setSaving(true)
    setError(null)
    try {
      await api.updateCharacterRegistry(record.character_id, buildPayload(form))
      onSaved()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setSaving(false)
    }
  }

  return (
    <form className="drawer-stack drawer-edit-form" onSubmit={handleSubmit}>
      {error && <div className="error-message">{error}</div>}

      <div className="drawer-edit-grid">
        <label className="drawer-edit-field">
          <span>Login</span>
          <input value={form.login} onChange={(e) => handleField('login', e.target.value)} required disabled={saving} />
        </label>
        <label className="drawer-edit-field">
          <span>Duração offattack (h, vazio = padrão)</span>
          <input type="number" min="1" max="24" step="0.5" value={form.offattack_duration_hours} onChange={(e) => handleField('offattack_duration_hours', e.target.value)} disabled={saving} />
        </label>
        <label className="drawer-edit-field">
          <span>Nome</span>
          <input value={form.nome} onChange={(e) => handleField('nome', e.target.value)} required disabled={saving} />
        </label>
        <label className="drawer-edit-field">
          <span>Classe</span>
          <select value={form.classe} onChange={(e) => handleField('classe', e.target.value)} disabled={saving}>
            {MEGAMU_CLASSES.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <label className="drawer-edit-field">
          <span>Resets</span>
          <input type="number" min="0" value={form.resets} onChange={(e) => handleField('resets', e.target.value)} disabled={saving} />
        </label>
        <label className="drawer-edit-field">
          <span>Level</span>
          <input type="number" min="1" value={form.level} onChange={(e) => handleField('level', e.target.value)} disabled={saving} />
        </label>
        <label className="drawer-edit-field">
          <span>Master Level</span>
          <input type="number" min="0" value={form.master_level} onChange={(e) => handleField('master_level', e.target.value)} disabled={saving} />
        </label>
        <label className="drawer-edit-field">
          <span>Ruud</span>
          <input type="number" min="0" value={form.ruud} onChange={(e) => handleField('ruud', e.target.value)} disabled={saving} />
        </label>
        <label className="drawer-edit-field drawer-edit-field--full">
          <span>Status</span>
          <select value={form.status_geral} onChange={(e) => handleField('status_geral', e.target.value)} disabled={saving}>
            <option value="">Sem status</option>
            <option value="em uso">Em uso</option>
            {farmTypes.map((t) => (
              <option key={t} value={`farm - ${t.toLowerCase()}`}>Farm - {t}</option>
            ))}
            <option value="up">UP</option>
            <option value="santa">SANTA</option>
          </select>
        </label>
        <label className="drawer-edit-field drawer-edit-field--full">
          <span>Observações do personagem</span>
          <textarea rows={2} value={form.character_observacoes} onChange={(e) => handleField('character_observacoes', e.target.value)} disabled={saving} />
        </label>
        <label className="drawer-edit-field drawer-edit-field--full">
          <span>Observações da conta</span>
          <textarea rows={2} value={form.account_observacoes} onChange={(e) => handleField('account_observacoes', e.target.value)} disabled={saving} />
        </label>
      </div>

      <div className="drawer-edit-actions">
        <button type="button" className="btn btn--ghost" onClick={onCancel} disabled={saving}>Cancelar</button>
        <button type="submit" className="btn btn--primary" disabled={saving}>{saving ? 'Salvando...' : 'Salvar'}</button>
      </div>
    </form>
  )
}

function buildPayload(form: RegistryForm): CharacterRegistryPayload {
  const duration = form.offattack_duration_hours.trim()
  return {
    login: form.login.trim(),
    account_observacoes: normalizeOptional(form.account_observacoes),
    nome: form.nome.trim(),
    classe: form.classe,
    resets: Number(form.resets) || 0,
    level: Number(form.level) || 1,
    master_level: Number(form.master_level) || 0,
    ruud: Number(form.ruud) || 0,
    status_geral: normalizeOptional(form.status_geral),
    offattack_duration_hours: duration ? Number(duration) : null,
    character_observacoes: normalizeOptional(form.character_observacoes),
  }
}

export function CharactersPage() {
  const { setDrawer, drawer } = useAppShell()
  const [records, setRecords] = useState<CharacterRegistry[]>([])
  const [form, setForm] = useState<RegistryForm>(createEmptyForm)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [classFilter, setClassFilter] = useState('todos')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [syncing, setSyncing] = useState(false)
  const [syncResult, setSyncResult] = useState<CharacterRegistrySyncResult | null>(null)
  const { farmTypes } = useFarmTypes()

  const classes = Array.from(new Set(records.map((r) => r.classe).filter(Boolean))).sort()

  const filteredRows = records.filter((r) => {
    const term = search.trim().toLowerCase()
    const matchSearch = !term || r.nome.toLowerCase().includes(term) || r.login.toLowerCase().includes(term)
    const matchClass = classFilter === 'todos' || r.classe === classFilter
    return matchSearch && matchClass
  })

  const emUsoCount = records.filter((r) => r.status_geral && r.status_geral.trim() !== '').length

  const loadData = useCallback(async () => {
    setLoading(true)
    setError(null)

    try {
      const data = await api.listCharacterRegistry()
      setRecords(data)
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  const syncFromMegamu = useCallback(async () => {
    setSyncing(true)
    setSyncResult(null)

    try {
      const result = await api.syncCharacterRegistry()
      setSyncResult(result)

      if (result.updated.length > 0) {
        await loadData()
      }
    } catch {
      // sync failure is non-critical
    } finally {
      setSyncing(false)
    }
  }, [loadData])

  const loadDataAndSync = useCallback(async () => {
    await loadData()
    await syncFromMegamu()
  }, [loadData, syncFromMegamu])

  useEffect(() => {
    void loadDataAndSync()
  }, [loadDataAndSync])

  function resetForm() {
    setEditingId(null)
    setForm(createEmptyForm())
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<boolean> {
    event.preventDefault()
    setSaving(true)
    setError(null)
    setMessage(null)

    try {
      if (editingId) {
        await api.updateCharacterRegistry(editingId, buildPayload(form))
        setMessage('Personagem atualizado com sucesso.')
      } else {
        await api.createCharacterRegistry(buildPayload(form))
        setMessage('Personagem cadastrado com sucesso.')
      }

      resetForm()
      await loadData()
      return true
    } catch (err) {
      setError(getErrorMessage(err))
      return false
    } finally {
      setSaving(false)
    }
  }

  async function handleDelete(record: CharacterRegistry) {
    const confirmed = window.confirm(`Excluir o cadastro de ${record.nome} (${record.login})?`)
    if (!confirmed) return

    setError(null)
    setMessage(null)

    try {
      await api.deleteCharacterRegistry(record.character_id)

      if (editingId === record.character_id) resetForm()
      if (selectedId === String(record.character_id)) {
        setSelectedId(null)
        setDrawer(null)
      }

      setMessage('Cadastro removido com sucesso.')
      await loadData()
    } catch (err) {
      setError(getErrorMessage(err))
    }
  }

  function openEditDrawer(record: CharacterRegistry) {
    const rowId = String(record.character_id)
    setSelectedId(rowId)
    setDrawer({
      title: record.nome,
      subtitle: `${record.login} · ${record.classe}`,
      content: (
        <CharacterEditDrawer
          record={record}
          farmTypes={farmTypes}
          onSaved={() => {
            setSelectedId(null)
            setDrawer(null)
            void loadData()
          }}
          onCancel={() => {
            setSelectedId(null)
            setDrawer(null)
          }}
        />
      ),
    })
  }

  const columns = [
    { id: 'nome', header: 'Personagem', render: (row: CharacterRegistry) => <strong>{row.nome}</strong> },
    { id: 'login', header: 'Login', render: (row: CharacterRegistry) => row.login },
    { id: 'classe', header: 'Classe', render: (row: CharacterRegistry) => row.classe },
    { id: 'resets', header: 'Resets', width: '70px', render: (row: CharacterRegistry) => row.resets },
    { id: 'level', header: 'Level', width: '70px', render: (row: CharacterRegistry) => row.level },
    { id: 'ml', header: 'ML', width: '60px', render: (row: CharacterRegistry) => row.master_level },
    {
      id: 'ruud',
      header: 'Ruud',
      render: (row: CharacterRegistry) => {
        const color = row.ruud >= 1_000_000 ? '#FB923C' : row.ruud >= 100_000 ? 'var(--success)' : 'var(--text-h)'
        return <span style={{ color, fontWeight: 500 }}>{row.ruud.toLocaleString('pt-BR')}</span>
      },
    },
    {
      id: 'acoes',
      header: 'Ações',
      width: '100px',
      render: (row: CharacterRegistry) => (
        <div className="table-actions">
          <button
            type="button"
            className="button button--danger"
            onClick={(event) => {
              event.stopPropagation()
              void handleDelete(row)
            }}
          >
            Excluir
          </button>
        </div>
      ),
    },
  ]

  const [activeClassModal, setActiveClassModal] = useState<string | null>(null)
  const [formModalOpen, setFormModalOpen] = useState(false)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !drawer) {
        setActiveClassModal(null)
        setFormModalOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [drawer])

  const groupedSections = (() => {
    const sections: { label: string; rows: CharacterRegistry[] }[] = []

    for (const cls of MEGAMU_CLASSES) {
      const rows = filteredRows.filter((r) => r.classe === cls)
      sections.push({ label: cls, rows })
    }

    const otherRows = filteredRows.filter((r) => !MEGAMU_CLASSES_SET.has(r.classe))
    if (otherRows.length > 0) {
      sections.push({ label: 'Outros', rows: otherRows })
    }

    return sections
  })()

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="Base cadastral"
        title="Personagens"
        description="Cadastro unificado de login e personagem. Personagens marcados como 'em uso' aparecem no Dashboard."
        actions={
          <>
            <button type="button" className="button" onClick={() => { resetForm(); setFormModalOpen(true) }}>
              + Novo personagem
            </button>
            <button type="button" className="button button--secondary" onClick={() => void syncFromMegamu()} disabled={syncing}>
              {syncing ? 'Sincronizando...' : 'Sincronizar MEGAMU'}
            </button>
            <button type="button" className="button button--secondary" onClick={() => void loadData()}>
              Recarregar
            </button>
          </>
        }
      />

      {error && (
        <section className="surface">
          <div className="context-note">
            <strong>Erro</strong>
            <p>{error}</p>
          </div>
        </section>
      )}

      {message && (
        <section className="surface">
          <div className="context-note">
            <strong>Status</strong>
            <p>{message}</p>
          </div>
        </section>
      )}

      <section className="metric-grid metric-grid--compact">
        <MetricCard label="Total cadastrados" value={records.length} hint="Login + personagem unificados." />
        <MetricCard label="Ativos" value={emUsoCount} hint="Visíveis no Dashboard." tone="accent" />
      </section>

      {syncResult && (
        <section className="surface" style={{ padding: '14px 20px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', fontSize: '13px' }}>
            <span className={`dot${syncResult.error ? ' dot--off' : ''}`} style={{
              width: 7, height: 7, borderRadius: '50%', flexShrink: 0,
              background: syncResult.error ? 'var(--border)' : syncResult.updated.length > 0 ? 'var(--success)' : 'var(--accent)',
              boxShadow: syncResult.error ? 'none' : syncResult.updated.length > 0 ? '0 0 6px rgba(74,222,128,0.4)' : '0 0 6px rgba(124,158,255,0.3)',
            }} />
            {syncResult.error ? (
              <span style={{ color: 'var(--danger)' }}>{syncResult.error}</span>
            ) : syncResult.updated.length > 0 ? (
              <span>
                <strong style={{ color: 'var(--text-h)' }}>{syncResult.updated.length}</strong>{' '}
                personagem{syncResult.updated.length > 1 ? 's' : ''} atualizado{syncResult.updated.length > 1 ? 's' : ''} via MEGAMU
                <span style={{ color: 'var(--text-muted)', marginLeft: 6 }}>({syncResult.updated.join(', ')})</span>
              </span>
            ) : (
              <span style={{ color: 'var(--text-muted)' }}>Todos os personagens já estão atualizados.</span>
            )}
          </div>
        </section>
      )}

      {formModalOpen && (
        <div className="class-modal-overlay" onClick={() => setFormModalOpen(false)}>
          <div className="class-modal" onClick={(e) => e.stopPropagation()}>
            <div className="class-modal__header">
              <h2>Novo personagem</h2>
              <button type="button" className="button button--ghost" onClick={() => setFormModalOpen(false)}>✕</button>
            </div>
            <div className="class-modal__body" style={{ padding: '20px' }}>
              <form className="form-grid" onSubmit={async (e) => { const ok = await handleSubmit(e); if (ok) setFormModalOpen(false) }}>
                <label className="field">
                  <span>Login</span>
                  <input value={form.login} onChange={(e) => setForm((f) => ({ ...f, login: e.target.value }))} maxLength={100} required disabled={saving} placeholder="Login da conta MEGAMU" />
                </label>
                <label className="field">
                  <span>Nome do personagem</span>
                  <input value={form.nome} onChange={(e) => setForm((f) => ({ ...f, nome: e.target.value }))} maxLength={100} required disabled={saving} placeholder="Nome dentro do jogo" />
                </label>
                <label className="field">
                  <span>Classe</span>
                  <select value={form.classe} onChange={(e) => setForm((f) => ({ ...f, classe: e.target.value }))} required disabled={saving}>
                    <option value="">Selecione</option>
                    {MEGAMU_CLASSES.map((c) => <option key={c} value={c}>{c}</option>)}
                  </select>
                </label>
                <label className="field">
                  <span>Resets</span>
                  <input type="number" min="0" value={form.resets} onChange={(e) => setForm((f) => ({ ...f, resets: e.target.value }))} disabled={saving} />
                </label>
                <label className="field">
                  <span>Level</span>
                  <input type="number" min="1" value={form.level} onChange={(e) => setForm((f) => ({ ...f, level: e.target.value }))} disabled={saving} />
                </label>
                <label className="field">
                  <span>Master Level</span>
                  <input type="number" min="0" value={form.master_level} onChange={(e) => setForm((f) => ({ ...f, master_level: e.target.value }))} disabled={saving} />
                </label>
                <label className="field">
                  <span>Ruud</span>
                  <input type="number" min="0" value={form.ruud} onChange={(e) => setForm((f) => ({ ...f, ruud: e.target.value }))} disabled={saving} />
                </label>
                <label className="field">
                  <span>Status</span>
                  <select value={form.status_geral} onChange={(e) => setForm((f) => ({ ...f, status_geral: e.target.value }))} disabled={saving}>
                    <option value="">Sem status</option>
                    <option value="em uso">Em uso</option>
                    {farmTypes.map((t) => <option key={t} value={`farm - ${t.toLowerCase()}`}>Farm - {t}</option>)}
                    <option value="up">UP</option>
                    <option value="santa">SANTA</option>
                  </select>
                </label>
                <label className="field">
                  <span>Duração offattack (h, vazio = padrão)</span>
                  <input type="number" min="1" max="24" step="0.5" value={form.offattack_duration_hours} onChange={(e) => setForm((f) => ({ ...f, offattack_duration_hours: e.target.value }))} disabled={saving} />
                </label>
                <label className="field field--full">
                  <span>Observações do personagem</span>
                  <textarea rows={2} value={form.character_observacoes} onChange={(e) => setForm((f) => ({ ...f, character_observacoes: e.target.value }))} disabled={saving} />
                </label>
                <label className="field field--full">
                  <span>Observações da conta</span>
                  <textarea rows={2} value={form.account_observacoes} onChange={(e) => setForm((f) => ({ ...f, account_observacoes: e.target.value }))} disabled={saving} />
                </label>
                <p className="field--full" style={{ color: 'var(--text-muted, #94A3B8)', fontSize: '0.85em', margin: 0 }}>
                  A senha e as keys da conta são gerenciadas pelo agente local (a senha nunca é enviada ao site; as keys vêm do launcher automaticamente).
                </p>
                <div className="form-actions field--full">
                  <button type="submit" className="button" disabled={saving}>{saving ? 'Salvando...' : 'Cadastrar'}</button>
                  <button type="button" className="button button--ghost" onClick={() => setFormModalOpen(false)}>Cancelar</button>
                </div>
              </form>
            </div>
          </div>
        </div>
      )}

      <section className="surface">
        <div className="surface__header">
          <div>
            <h2>Personagens cadastrados</h2>
          </div>
        </div>

        <div className="form-grid">
          <label className="field">
            <span>Busca</span>
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Nome ou login"
            />
          </label>

          <label className="field">
            <span>Classe</span>
            <select value={classFilter} onChange={(e) => setClassFilter(e.target.value)}>
              <option value="todos">Todas</option>
              {classes.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
        </div>
      </section>

      {loading && filteredRows.length === 0 ? (
        <section className="surface">
          <div className="empty-state empty-state--compact">
            <div className="empty-state__body">
              <strong>Carregando...</strong>
              <p>Buscando personagens do banco de dados...</p>
            </div>
          </div>
        </section>
      ) : (
        <div className="class-card-grid">
          {groupedSections.map((section) => (
            <button
              key={section.label}
              type="button"
              className="class-card"
              onClick={() => setActiveClassModal(section.label)}
            >
              <span className="class-card__name">{section.label}</span>
              <span className="class-card__count">{section.rows.length}</span>
              <span className="class-card__hint">
                {section.rows.slice(0, 3).map((r) => r.nome).join(', ')}
                {section.rows.length > 3 ? '…' : ''}
              </span>
            </button>
          ))}
        </div>
      )}

      {activeClassModal && (() => {
        const section = groupedSections.find((s) => s.label === activeClassModal)
        if (!section) return null
        return (
          <div className="class-modal-overlay" onClick={() => setActiveClassModal(null)}>
            <div className="class-modal" onClick={(e) => e.stopPropagation()}>
              <div className="class-modal__header">
                <h2>{section.label} <span className="class-section__count">({section.rows.length})</span></h2>
                <button type="button" className="button button--ghost" onClick={() => setActiveClassModal(null)}>✕</button>
              </div>
              <div className="class-modal__body">
                <DataTable
                  columns={columns}
                  rows={section.rows}
                  getRowId={(row) => String(row.character_id)}
                  onRowClick={(row) => openEditDrawer(row)}
                  selectedRowId={selectedId}
                  emptyTitle="Nenhum personagem"
                  emptyDescription={`Nenhum personagem da família ${section.label} cadastrado.`}
                />
              </div>
            </div>
          </div>
        )
      })()}
    </div>
  )
}
