import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'

import { PageHeading } from '../components/PageHeading'
import { Panel } from '../components/Panel'
import { api, getErrorMessage } from '../lib/api'
import type { Category, CategoryPayload } from '../types/api'

interface CategoryFormState {
  nome: string
  descricao: string
  cor: string
  ativo: boolean
}

function createEmptyCategoryForm(): CategoryFormState {
  return {
    nome: '',
    descricao: '',
    cor: '#335c67',
    ativo: true,
  }
}

function normalizeOptional(value: string) {
  const trimmed = value.trim()
  return trimmed ? trimmed : null
}

function buildCategoryPayload(form: CategoryFormState): CategoryPayload {
  return {
    nome: form.nome.trim(),
    descricao: normalizeOptional(form.descricao),
    cor: normalizeOptional(form.cor),
    ativo: form.ativo,
  }
}

export function CategoriesPage() {
  const [categories, setCategories] = useState<Category[]>([])
  const [form, setForm] = useState<CategoryFormState>(createEmptyCategoryForm)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)

  async function loadCategories() {
    setLoading(true)
    setError(null)

    try {
      const data = await api.listCategories()
      setCategories(data)
    } catch (loadError) {
      setError(getErrorMessage(loadError))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void loadCategories()
  }, [])

  function resetForm() {
    setEditingId(null)
    setForm(createEmptyCategoryForm())
  }

  function startEdit(category: Category) {
    setEditingId(category.id)
    setMessage(null)
    setForm({
      nome: category.nome,
      descricao: category.descricao ?? '',
      cor: category.cor ?? '#335c67',
      ativo: category.ativo,
    })
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaving(true)
    setError(null)
    setMessage(null)

    try {
      const payload = buildCategoryPayload(form)

      if (editingId) {
        await api.updateCategory(editingId, payload)
        setMessage('Categoria atualizada com sucesso.')
      } else {
        await api.createCategory(payload)
        setMessage('Categoria criada com sucesso.')
      }

      resetForm()
      await loadCategories()
    } catch (submitError) {
      setError(getErrorMessage(submitError))
    } finally {
      setSaving(false)
    }
  }

  async function handleDelete(categoryId: number) {
    const confirmed = window.confirm('Excluir esta categoria e seus vinculos com personagens?')

    if (!confirmed) {
      return
    }

    setError(null)
    setMessage(null)

    try {
      await api.deleteCategory(categoryId)

      if (editingId === categoryId) {
        resetForm()
      }

      setMessage('Categoria removida com sucesso.')
      await loadCategories()
    } catch (deleteError) {
      setError(getErrorMessage(deleteError))
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="Classificacao operacional"
        title="Categorias"
        description="As categorias iniciais ja sao semeadas no backend, mas permanecem editaveis para acompanhar a operacao local do MEGAMU."
        actions={
          <button type="button" className="button button--secondary" onClick={() => void loadCategories()}>
            Recarregar
          </button>
        }
      />

      {error ? <div className="notice notice--error">{error}</div> : null}
      {message ? <div className="notice notice--success">{message}</div> : null}

      <div className="page-grid page-grid--balanced">
        <Panel
          title={editingId ? 'Editar categoria' : 'Nova categoria'}
          description="Cada categoria pode ser vinculada aos personagens por prioridade, status e configuracoes extras."
        >
          <form className="form-grid" onSubmit={handleSubmit}>
            <label className="field">
              <span>Nome</span>
              <input
                value={form.nome}
                onChange={(event) => setForm((current) => ({ ...current, nome: event.target.value }))}
                required
                maxLength={50}
              />
            </label>

            <label className="field">
              <span>Cor</span>
              <div className="color-field">
                <input
                  type="color"
                  value={form.cor}
                  onChange={(event) => setForm((current) => ({ ...current, cor: event.target.value }))}
                />
                <input
                  value={form.cor}
                  onChange={(event) => setForm((current) => ({ ...current, cor: event.target.value }))}
                  maxLength={20}
                />
              </div>
            </label>

            <label className="field field--checkbox">
              <input
                type="checkbox"
                checked={form.ativo}
                onChange={(event) => setForm((current) => ({ ...current, ativo: event.target.checked }))}
              />
              <span>Categoria ativa</span>
            </label>

            <label className="field field--full">
              <span>Descricao</span>
              <textarea
                value={form.descricao}
                onChange={(event) => setForm((current) => ({ ...current, descricao: event.target.value }))}
                rows={4}
              />
            </label>

            <div className="form-actions field--full">
              <button type="submit" className="button" disabled={saving}>
                {saving ? 'Salvando...' : editingId ? 'Atualizar categoria' : 'Criar categoria'}
              </button>

              <button type="button" className="button button--ghost" onClick={resetForm}>
                Limpar
              </button>
            </div>
          </form>
        </Panel>

        <Panel
          title="Mapa de categorias"
          description="Visao das categorias disponiveis para vincular aos personagens e distribuir a operacao."
        >
          {loading ? <div className="notice">Carregando categorias...</div> : null}

          {!loading && categories.length === 0 ? (
            <div className="notice">Nenhuma categoria encontrada.</div>
          ) : null}

          {categories.length > 0 ? (
            <div className="table-wrapper">
              <table>
                <thead>
                  <tr>
                    <th>Categoria</th>
                    <th>Status</th>
                    <th>Descricao</th>
                    <th>Acoes</th>
                  </tr>
                </thead>
                <tbody>
                  {categories.map((category) => (
                    <tr key={category.id}>
                      <td>
                        <div className="table-title">
                          <span
                            className="category-pill"
                            style={{ backgroundColor: category.cor ?? '#335c67' }}
                          />
                          <strong>{category.nome}</strong>
                        </div>
                      </td>
                      <td>
                        <span className={category.ativo ? 'badge badge--success' : 'badge'}>
                          {category.ativo ? 'Ativa' : 'Inativa'}
                        </span>
                      </td>
                      <td>{category.descricao ?? 'Sem descricao'}</td>
                      <td>
                        <div className="table-actions">
                          <button type="button" className="button button--ghost" onClick={() => startEdit(category)}>
                            Editar
                          </button>
                          <button
                            type="button"
                            className="button button--danger"
                            onClick={() => void handleDelete(category.id)}
                          >
                            Excluir
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </Panel>
      </div>
    </>
  )
}