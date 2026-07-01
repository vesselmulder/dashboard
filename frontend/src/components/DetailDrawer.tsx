import { useEffect } from 'react'

import type { DrawerConfig } from '../types/ui'

interface DetailDrawerProps {
  drawer: DrawerConfig | null
  onClose: () => void
}

export function DetailDrawer({ drawer, onClose }: DetailDrawerProps) {
  useEffect(() => {
    if (!drawer) {
      return undefined
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        onClose()
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [drawer, onClose])

  if (!drawer) {
    return null
  }

  return (
    <div className="detail-drawer__backdrop" onClick={onClose}>
      <aside className="detail-drawer" onClick={(event) => event.stopPropagation()}>
        <header className="detail-drawer__header">
          <div>
            <span className="detail-drawer__label">Detalhes</span>
            <h2>{drawer.title}</h2>
            {drawer.subtitle ? <p>{drawer.subtitle}</p> : null}
          </div>

          <button type="button" className="detail-drawer__close" onClick={onClose}>
            Fechar
          </button>
        </header>

        <div className="detail-drawer__content">{drawer.content}</div>
      </aside>
    </div>
  )
}