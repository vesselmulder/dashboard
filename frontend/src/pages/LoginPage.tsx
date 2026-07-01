import { type FormEvent, useState } from 'react'
import { useAuth } from '../contexts/useAuth'
import { getErrorMessage } from '../lib/api'

export function LoginPage() {
  const { login } = useAuth()
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      await login(name, code)
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-logo">
          <span className="login-logo-mark">D</span>
          <span className="login-logo-text">Dashboard</span>
        </div>

        <h1 className="login-title">Entrar</h1>

        <form onSubmit={(e) => { void handleSubmit(e) }} className="login-form">
          <div className="login-field">
            <label htmlFor="name" className="login-label">Apelido</label>
            <input
              id="name"
              type="text"
              autoComplete="username"
              required
              className="login-input"
              placeholder="seu apelido"
              value={name}
              onChange={(e) => setName(e.target.value)}
              disabled={loading}
            />
          </div>

          <div className="login-field">
            <label htmlFor="code" className="login-label">Código de acesso</label>
            <input
              id="code"
              type="password"
              autoComplete="current-password"
              required
              className="login-input"
              placeholder="código fornecido pelo dono"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              disabled={loading}
            />
          </div>

          {error && <p className="login-error">{error}</p>}

          <button type="submit" className="login-btn" disabled={loading}>
            {loading ? 'Aguarde...' : 'Entrar'}
          </button>
        </form>
      </div>
    </div>
  )
}
