import type { ReactNode } from 'react'

export interface DrawerConfig {
  title: string
  subtitle?: string
  content: ReactNode
}

export interface SidebarContextConfig {
  title: string
  description?: string
  content: ReactNode
}

export interface NavigationItem {
  to: string
  label: string
  shortLabel: string
  description: string
  icon: string
}

export interface NavigationGroup {
  title: string
  items: NavigationItem[]
}
