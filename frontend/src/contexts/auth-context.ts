import { createContext } from 'react'
import type { UserRead } from '../types/api'

export interface AuthContextValue {
  isAuthenticated: boolean
  isChecking: boolean
  user: UserRead | null
  isAdmin: boolean
  login: (name: string, code: string) => Promise<void>
  logout: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)
