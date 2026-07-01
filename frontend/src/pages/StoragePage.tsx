import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'

import { DataTable } from '../components/DataTable'
import { useAppShell } from '../components/useAppShell'
import { api, getErrorMessage } from '../lib/api'
import type { CharacterRegistry, StorageProfile, StorageProfilePayload } from '../types/api'

interface StorageFormState {
  character_id: string
  categoria_item: string
  ultima_movimentacao: string
  observacoes: string
}

function createEmptyStorageForm(characterId = ''): StorageFormState {
  return {
    character_id: characterId,
    categoria_item: '',
    ultima_movimentacao: '',
    observacoes: '',
  }
}

function normalizeOptional(value: string) {
  const trimmed = value.trim()
  return trimmed.length > 0 ? trimmed : null
}

function buildStoragePayload(form: StorageFormState): StorageProfilePayload {
  return {
    character_id: Number(form.character_id),
    tipo_armazenamento: 'bau',
    categoria_item: normalizeOptional(form.categoria_item),
    subcategoria_item: null,
    lotacao_estimada: null,
    ultima_movimentacao: normalizeOptional(form.ultima_movimentacao),
    regra_destino: null,
    observacoes: normalizeOptional(form.observacoes),
  }
}

export function StoragePage() {
  const { setDrawer } = useAppShell()
  const [records, setRecords] = useState<StorageProfile[]>([])
  const [characters, setCharacters] = useState<CharacterRegistry[]>([])
  const [form, setForm] = useState<StorageFormState>(createEmptyStorageForm)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [categoryFilter, setCategoryFilter] = useState('todos')
  const [selectedId, setSelectedId] = useState<string | null>(null)

  const categories = Array.from(
    new Set(records.map((record) => record.categoria_item).filter((value): value is string => Boolean(value))),
  )

  const defaultCharacterId = characters[0] ? String(characters[0].character_id) : ''

  const filteredRows = records.filter((record) => {
    return categoryFilter === 'todos' || record.categoria_item === categoryFilter
  })

  useEffect(() => {
    void loadData()
  }, [])

  async function loadData() {
    setLoading(true)
    setError(null)

    try {
      const [storageData, registryData] = await Promise.all([api.listStorageProfiles(), api.listCharacterRegistry()])

      setRecords(storageData)
      setCharacters(registryData)
      setForm((current) => {
        if (current.character_id || registryData.length === 0) {
          return current
        }

        return {
          ...current,
          character_id: String(registryData[0].character_id),
        }
      })
    } catch (loadError) {
      setError(getErrorMessage(loadError))
    } finally {
      setLoading(false)
    }
  }

  function resetForm(nextCharacterId = defaultCharacterId) {
    setEditingId(null)
    setForm(createEmptyStorageForm(nextCharacterId))
  }

  function startEdit(record: StorageProfile) {
    setEditingId(record.id)
    setMessage(null)
    setForm({
      character_id: String(record.character_id),
      categoria_item: record.categoria_item ?? '',
      ultima_movimentacao: record.ultima_movimentacao ?? '',
      observacoes: record.observacoes ?? '',
    })
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    if (!form.character_id) {
      setError('Cadastre um personagem antes de criar um perfil de baú.')
      return
    }

    setSaving(true)
    setError(null)
    setMessage(null)

    try {
      const payload = buildStoragePayload(form)

      if (editingId) {
        await api.updateStorageProfile(editingId, payload)
        setMessage('Perfil de baú atualizado com sucesso.')
      } else {
        await api.createStorageProfile(payload)
        setMessage('Perfil de baú criado com sucesso.')
      }

      resetForm(form.character_id)
      await loadData()
    } catch (submitError) {
      setError(getErrorMessage(submitError))
    } finally {
      setSaving(false)
    }
  }

  async function handleDelete(record: StorageProfile) {
    const confirmed = window.confirm(`Excluir o perfil de baú de ${record.character_nome}?`)

    if (!confirmed) {
      return
    }

    setError(null)
    setMessage(null)

    try {
      await api.deleteStorageProfile(record.id)

      if (editingId === record.id) {
        resetForm()
      }

      if (selectedId === String(record.id)) {
        setSelectedId(null)
        setDrawer(null)
      }

      setMessage('Perfil de baú removido com sucesso.')
      await loadData()
    } catch (deleteError) {
      setError(getErrorMessage(deleteError))
    }
  }

  function openStorageDrawer(record: StorageProfile) {
    setSelectedId(String(record.id))
    setDrawer({
      title: record.character_nome,
      subtitle: `${record.account_login} · ${record.character_classe}`,
      content: (
        <div className="drawer-stack">
          <div className="detail-grid">
            <div>
              <span>Conta</span>
              <strong>{record.account_login}</strong>
            </div>
            <div>
              <span>Classe</span>
              <strong>{record.character_classe}</strong>
            </div>
            <div>
              <span>Tipo</span>
              <strong>{record.tipo_armazenamento ?? 'bau'}</strong>
            </div>
            <div>
              <span>Categoria</span>
              <strong>{record.categoria_item ?? 'Sem informacao'}</strong>
            </div>
            <div>
              <span>Ultima movimentacao</span>
              <strong>{record.ultima_movimentacao ?? 'Sem informacao'}</strong>
            </div>
          </div>

          <div className="drawer-section">
            <span className="drawer-section__label">Observacoes</span>
            <p>{record.observacoes ?? 'Sem observacoes.'}</p>
          </div>
        </div>
      ),
    })
  }

  const columns = [
    { id: 'personagem', header: 'Personagem baú', render: (row: StorageProfile) => <strong>{row.character_nome}</strong> },
    { id: 'conta', header: 'Conta', render: (row: StorageProfile) => row.account_login },
    {
      id: 'categoria',
      header: 'Categoria de item',
      render: (row: StorageProfile) => row.categoria_item ?? 'Sem informacao',
    },
    {
      id: 'movimentacao',
      header: 'Ultima movimentacao',
      render: (row: StorageProfile) => row.ultima_movimentacao ?? 'Sem informacao',
    },
    {
      id: 'observacao',
      header: 'Observacoes',
      render: (row: StorageProfile) => row.observacoes ?? 'Sem observacoes',
    },
    {
      id: 'acoes',
      header: 'Acoes',
      render: (row: StorageProfile) => (
        <div className="table-actions">
          <button
            type="button"
            className="button button--ghost"
            onClick={(event) => {
              event.stopPropagation()
              startEdit(row)
            }}
          >
            Editar
          </button>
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

  return (
    <div className="page-stack">
      {error ? (
        <section className="surface">
          <div className="context-note">
            <strong>Erro</strong>
            <p>{error}</p>
          </div>
        </section>
      ) : null}

      {message ? (
        <section className="surface">
          <div className="context-note">
            <strong>Status</strong>
            <p>{message}</p>
          </div>
        </section>
      ) : null}

      <section className="surface">
        <div className="surface__header">
          <div>
            <h2>{editingId ? 'Editar baú' : 'Novo baú'}</h2>
            <p>A conta continua sendo cadastrada em Personagens. Aqui você só vincula um perfil simples de baú a um personagem já existente.</p>
          </div>

          <button type="button" className="button button--secondary" onClick={() => void loadData()}>
            Recarregar
          </button>
        </div>

        {characters.length === 0 && !loading ? (
          <div className="context-note">
            <strong>Nenhum personagem disponível</strong>
            <p>Cadastre o login e o personagem na aba Personagens antes de criar um perfil de baú.</p>
          </div>
        ) : null}

        <form className="form-grid" onSubmit={handleSubmit}>
          <label className="field">
            <span>Personagem</span>
            <select
              value={form.character_id}
              onChange={(event) => setForm((current) => ({ ...current, character_id: event.target.value }))}
              disabled={characters.length === 0 || saving}
              required
            >
              <option value="">Selecione</option>
              {characters.map((character) => (
                <option key={character.character_id} value={character.character_id}>
                  {character.nome} · {character.login}
                </option>
              ))}
            </select>
          </label>

          <label className="field">
            <span>Categoria de item</span>
            <input
              value={form.categoria_item}
              onChange={(event) => setForm((current) => ({ ...current, categoria_item: event.target.value }))}
              maxLength={100}
            />
          </label>


          <label className="field field--full">
            <span>Ultima movimentacao</span>
            <input
              value={form.ultima_movimentacao}
              onChange={(event) => setForm((current) => ({ ...current, ultima_movimentacao: event.target.value }))}
              maxLength={50}
              placeholder="Ex.: Hoje, 21:15"
            />
          </label>

          <label className="field field--full">
            <span>Observacoes</span>
            <textarea
              rows={3}
              value={form.observacoes}
              onChange={(event) => setForm((current) => ({ ...current, observacoes: event.target.value }))}
            />
          </label>

          <div className="form-actions field--full">
            <button type="submit" className="button" disabled={saving || characters.length === 0}>
              {saving ? 'Salvando...' : editingId ? 'Atualizar baú' : 'Criar baú'}
            </button>

            <button type="button" className="button button--ghost" onClick={() => resetForm()}>
              Limpar
            </button>
          </div>
        </form>
      </section>

      <section className="surface">
        <div className="surface__header">
          <div>
            <h2>Baús</h2>
          </div>
        </div>

        <div className="form-grid">
          <label className="field">
            <span>Categoria de item</span>
            <select value={categoryFilter} onChange={(event) => setCategoryFilter(event.target.value)}>
              <option value="todos">Todas</option>
              {categories.map((category) => (
                <option key={category} value={category}>
                  {category}
                </option>
              ))}
            </select>
          </label>
        </div>

        <DataTable
          columns={columns}
          rows={filteredRows}
          getRowId={(row) => String(row.id)}
          onRowClick={openStorageDrawer}
          selectedRowId={selectedId}
          emptyTitle={loading ? 'Carregando baús...' : 'Nenhum baú encontrado'}
          emptyDescription={
            loading
              ? 'Aguarde a leitura dos perfis de armazenamento.'
              : 'Cadastre um baú usando o formulário acima ou ajuste os filtros logísticos.'
          }
        />
      </section>
    </div>
  )
}
