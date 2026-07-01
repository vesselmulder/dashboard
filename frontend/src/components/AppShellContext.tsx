import type { ReactNode } from 'react'

import { AppShellContext, type AppShellContextValue } from './app-shell-context'

export function AppShellContextProvider({
  value,
  children,
}: {
  value: AppShellContextValue
  children: ReactNode
}) {
  return <AppShellContext.Provider value={value}>{children}</AppShellContext.Provider>
}
