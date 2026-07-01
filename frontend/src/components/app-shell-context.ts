import { createContext, type Dispatch, type SetStateAction } from 'react'

import type { DrawerConfig, SidebarContextConfig } from '../types/ui'

export interface AppShellContextValue {
  contextSidebar: SidebarContextConfig | null
  setContextSidebar: Dispatch<SetStateAction<SidebarContextConfig | null>>
  drawer: DrawerConfig | null
  setDrawer: Dispatch<SetStateAction<DrawerConfig | null>>
  mainSidebarCollapsed: boolean
  setMainSidebarCollapsed: Dispatch<SetStateAction<boolean>>
}

export const AppShellContext = createContext<AppShellContextValue | null>(null)
