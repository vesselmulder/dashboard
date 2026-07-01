import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, clearTokens, hasStoredSession } from '../lib/api'
import type { UserRead } from '../types/api'
import { AuthContext } from './auth-context'

export function AuthProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate()
  const [isAuthenticated, setIsAuthenticated] = useState(false)
  const [isChecking, setIsChecking] = useState(true)
  const [user, setUser] = useState<UserRead | null>(null)

  const logout = useCallback(async () => {
    await api.logout().catch(() => undefined)
    clearTokens()
    setUser(null)
    setIsAuthenticated(false)
    navigate('/login', { replace: true })
  }, [navigate])

  // api.ts dispara este evento quando o refresh falha (sessão expirada).
  useEffect(() => {
    const handler = () => {
      clearTokens()
      setUser(null)
      setIsAuthenticated(false)
      navigate('/login', { replace: true })
    }
    window.addEventListener('auth:unauthorized', handler)
    return () => window.removeEventListener('auth:unauthorized', handler)
  }, [navigate])

  // Restaura a sessão no boot: se há refresh token salvo, api.me() resolve
  // (com refresh automático via request()).
  useEffect(() => {
    let cancelled = false
    async function restore() {
      if (!hasStoredSession()) {
        if (!cancelled) setIsChecking(false)
        return
      }
      try {
        const me = await api.me()
        if (!cancelled) {
          setUser(me)
          setIsAuthenticated(true)
        }
      } catch {
        clearTokens()
        if (!cancelled) {
          setUser(null)
          setIsAuthenticated(false)
        }
      } finally {
        if (!cancelled) setIsChecking(false)
      }
    }
    void restore()
    return () => { cancelled = true }
  }, [])

  const login = useCallback(
    async (name: string, code: string) => {
      await api.login(name, code)
      const me = await api.me()
      setUser(me)
      setIsAuthenticated(true)
      navigate('/dashboard', { replace: true })
    },
    [navigate],
  )

  return (
    <AuthContext.Provider
      value={{
        isAuthenticated,
        isChecking,
        user,
        isAdmin: user?.is_admin ?? false,
        login,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}
