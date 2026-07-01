import { useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import { Outlet, useLocation } from 'react-router-dom'

import type { DrawerConfig, SidebarContextConfig } from '../types/ui'

import { AppShellContextProvider } from './AppShellContext'
import { DetailDrawer } from './DetailDrawer'
import { SidebarMain } from './SidebarMain'

export function AppShell() {
  const location = useLocation()
  const [mainSidebarCollapsed, setMainSidebarCollapsed] = useState(false)

  function handleToggleSidebar() {
    setMainSidebarCollapsed((current) => !current)
  }

  return (
    <div className={mainSidebarCollapsed ? 'app-shell app-shell--collapsed' : 'app-shell'}>
      <SidebarMain
        collapsed={mainSidebarCollapsed}
        onToggle={handleToggleSidebar}
      />

      <RouteWorkspace
        key={location.pathname}
        mainSidebarCollapsed={mainSidebarCollapsed}
        setMainSidebarCollapsed={setMainSidebarCollapsed}
      />
    </div>
  )
}

function RouteWorkspace({
  mainSidebarCollapsed,
  setMainSidebarCollapsed,
}: {
  mainSidebarCollapsed: boolean
  setMainSidebarCollapsed: Dispatch<SetStateAction<boolean>>
}) {
  const [contextSidebar, setContextSidebar] = useState<SidebarContextConfig | null>(null)
  const [drawer, setDrawer] = useState<DrawerConfig | null>(null)

  return (
    <AppShellContextProvider
      value={{
        contextSidebar,
        setContextSidebar,
        drawer,
        setDrawer,
        mainSidebarCollapsed,
        setMainSidebarCollapsed,
      }}
    >
      <div className="workspace">
        <main className="workspace-content">
          <Outlet />
        </main>
      </div>

      <DetailDrawer drawer={drawer} onClose={() => setDrawer(null)} />
    </AppShellContextProvider>
  )
}
