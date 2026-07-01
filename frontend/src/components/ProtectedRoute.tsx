import { Navigate, Outlet } from 'react-router-dom'
import { useAuth } from '../contexts/useAuth'

export function ProtectedRoute() {
  const { isAuthenticated, isChecking } = useAuth()
  if (isChecking) return null
  return isAuthenticated ? <Outlet /> : <Navigate to="/login" replace />
}
