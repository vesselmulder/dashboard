import { Navigate, Route, Routes } from 'react-router-dom'

import { AppShell } from './components/AppShell'
import { ProtectedRoute } from './components/ProtectedRoute'
import { AuthProvider } from './contexts/AuthContext'
import { useAuth } from './contexts/useAuth'
import { AdminPage } from './pages/AdminPage'
import { BossLogPage } from './pages/BossLogPage'
import { CategoriesPage } from './pages/CategoriesPage'
import { CharactersPage } from './pages/CharactersPage'
import { DashboardPage } from './pages/DashboardPage'
import { DownloadPage } from './pages/DownloadPage'
import { EventsPage } from './pages/EventsPage'
import { LoginPage } from './pages/LoginPage'
import { ManualPage } from './pages/ManualPage'
import { SettingsPage } from './pages/SettingsPage'
import { StoragePage } from './pages/StoragePage'

function AdminRoute() {
  const { user } = useAuth()
  if (!user) return null
  return user.is_admin ? <AdminPage /> : <Navigate to="/dashboard" replace />
}

function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<LoginPage />} />

        <Route element={<ProtectedRoute />}>
          <Route element={<AppShell />}>
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/boss-log" element={<BossLogPage />} />
            <Route path="/events" element={<EventsPage />} />
            <Route path="/characters" element={<CharactersPage />} />
            <Route path="/storage" element={<StoragePage />} />
            <Route path="/categories" element={<CategoriesPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/download" element={<DownloadPage />} />
            <Route path="/manual" element={<ManualPage />} />
            <Route path="/admin" element={<AdminRoute />} />
            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Route>
        </Route>
      </Routes>
    </AuthProvider>
  )
}

export default App
