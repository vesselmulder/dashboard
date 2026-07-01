import { useEffect, useState, type FormEvent } from 'react'

import { PageHeader } from '../components/PageHeader'
import { StatusBadge } from '../components/StatusBadge'
import { useAuth } from '../contexts/useAuth'
import { api, getErrorMessage } from '../lib/api'
import type { AdminUserRead } from '../types/api'

export function AdminPage() {
  const { user: currentUser } = useAuth()
  const [users, setUsers] = useState<AdminUserRead[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)

  /* Código recém-gerado, mostrado uma vez para o dono copiar */
  const [generated, setGenerated] = useState<{ name: string; code: string } | null>(null)
  const [copied, setCopied] = useState(false)

  /* ── Criar acesso ── */
  const [newName, setNewName] = useState('')
  const [newIsAdmin, setNewIsAdmin] = useState(false)
  const [creating, setCreating] = useState(false)

  function loadUsers() {
    setLoading(true)
    api.adminListUsers()
      .then(setUsers)
      .catch((err) => setError(getErrorMessage(err)))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    loadUsers()
  }, [])

  function showCode(name: string | null, code: string) {
    setGenerated({ name: name ?? '', code })
    setCopied(false)
  }

  async function copyCode() {
    if (!generated) return
    try {
      await navigator.clipboard.writeText(generated.code)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }

  async function handleCreate(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setCreating(true)
    try {
      const created = await api.adminCreateUser({ name: newName.trim(), is_admin: newIsAdmin })
      showCode(created.name, created.code)
      setNewName('')
      setNewIsAdmin(false)
      loadUsers()
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setCreating(false)
    }
  }

  async function handleRegenerate(user: AdminUserRead) {
    if (!window.confirm(`Gerar um novo código para "${user.name ?? '(sem nome)'}"? O código atual deixará de funcionar.`)) return
    setError(null)
    setBusyId(user.id)
    try {
      const updated = await api.adminRegenerateCode(user.id)
      showCode(updated.name, updated.code)
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusyId(null)
    }
  }

  async function handleToggleActive(userId: number) {
    setError(null)
    setBusyId(userId)
    try {
      const updated = await api.adminToggleUserActive(userId)
      setUsers((prev) => prev.map((u) => (u.id === updated.id ? updated : u)))
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusyId(null)
    }
  }

  async function handleDelete(user: AdminUserRead) {
    if (!window.confirm(`Apagar "${user.name ?? '(sem nome)'}" e TODOS os dados dele? Esta ação não pode ser desfeita.`)) return
    setError(null)
    setBusyId(user.id)
    try {
      await api.adminDeleteUser(user.id)
      setUsers((prev) => prev.filter((u) => u.id !== user.id))
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="page-stack">
      <PageHeader eyebrow="Administração" title="Acessos" description="Crie acessos e gere os códigos de login de cada pessoa." />

      {error && (
        <div className="context-note">
          <strong>Erro</strong>
          <p>{error}</p>
        </div>
      )}

      {generated && (
        <div className="context-note" style={{ borderColor: 'var(--success)' }}>
          <strong>Código de acesso de "{generated.name}"</strong>
          <p style={{ margin: '8px 0' }}>
            Copie e envie agora — por segurança, ele <strong>não é mostrado de novo</strong>. Se perder, gere um novo.
          </p>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
            <code style={{ fontSize: '18px', fontWeight: 700, letterSpacing: '1px', padding: '6px 10px', background: 'var(--surface-2, rgba(255,255,255,0.06))', borderRadius: '6px' }}>
              {generated.code}
            </code>
            <button type="button" className="btn btn--sm btn--secondary" onClick={() => void copyCode()}>
              {copied ? 'Copiado!' : 'Copiar'}
            </button>
            <button type="button" className="btn btn--sm" onClick={() => setGenerated(null)}>
              Fechar
            </button>
          </div>
        </div>
      )}

      <div className="surface">
        <form className="form-grid" onSubmit={(e) => { void handleCreate(e) }} style={{ padding: '16px' }}>
          <strong>Novo acesso</strong>
          <label className="field">
            <span>Apelido / nome</span>
            <input type="text" value={newName} onChange={(e) => setNewName(e.target.value)} required placeholder="ex.: João, Conta 2" />
          </label>
          <label className="field field--checkbox">
            <input type="checkbox" checked={newIsAdmin} onChange={(e) => setNewIsAdmin(e.target.checked)} />
            <span>Tornar administrador</span>
          </label>
          <button type="submit" className="btn btn--primary btn--sm" disabled={creating}>
            {creating ? 'Criando...' : 'Criar acesso e gerar código'}
          </button>
        </form>
      </div>

      <div className="surface">
        <div className="data-table__wrapper">
          <table className="data-table">
            <thead>
              <tr>
                <th>Nome</th>
                <th>Status</th>
                <th>Chars</th>
                <th>Contas</th>
                <th>Criado em</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {loading && (
                <tr><td colSpan={6} style={{ textAlign: 'center', color: 'var(--text-muted)' }}>Carregando...</td></tr>
              )}
              {!loading && users.map((user) => {
                const isSelf = currentUser?.id === user.id
                return (
                  <tr key={user.id} className="data-table__row">
                    <td>
                      {user.name || <span style={{ color: 'var(--text-muted)', fontStyle: 'italic' }}>(sem nome)</span>}
                      {user.is_admin && (
                        <span style={{ marginLeft: '6px', fontSize: '11px', color: 'var(--warning)', fontWeight: 600 }}>ADMIN</span>
                      )}
                      {isSelf && (
                        <span style={{ marginLeft: '6px', fontSize: '11px', color: 'var(--text-muted)' }}>(você)</span>
                      )}
                    </td>
                    <td>
                      <StatusBadge label={user.is_active ? 'Ativo' : 'Inativo'} tone={user.is_active ? 'success' : 'danger'} />
                    </td>
                    <td style={{ textAlign: 'center' }}>{user.character_count}</td>
                    <td style={{ textAlign: 'center' }}>{user.account_count}</td>
                    <td style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
                      {new Date(user.created_at).toLocaleDateString('pt-BR')}
                    </td>
                    <td>
                      <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                        <button
                          type="button"
                          className="btn btn--sm btn--secondary"
                          disabled={busyId === user.id}
                          onClick={() => void handleRegenerate(user)}
                        >
                          Gerar novo código
                        </button>
                        <button
                          type="button"
                          className={`btn btn--sm ${user.is_active ? 'btn--secondary' : 'btn--primary'}`}
                          disabled={busyId === user.id || isSelf}
                          title={isSelf ? 'Você não pode desativar a si mesmo' : undefined}
                          onClick={() => void handleToggleActive(user.id)}
                        >
                          {busyId === user.id ? '...' : user.is_active ? 'Desativar' : 'Ativar'}
                        </button>
                        <button
                          type="button"
                          className="btn btn--sm btn--danger"
                          disabled={busyId === user.id || isSelf}
                          title={isSelf ? 'Você não pode apagar a si mesmo' : undefined}
                          onClick={() => void handleDelete(user)}
                        >
                          Apagar
                        </button>
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
