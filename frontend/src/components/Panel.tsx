import type { ReactNode } from 'react'

interface PanelProps {
  title: string
  description?: string
  actions?: ReactNode
  children: ReactNode
  className?: string
}

export function Panel({ title, description, actions, children, className }: PanelProps) {
  const panelClassName = className ? `panel ${className}` : 'panel'

  return (
    <section className={panelClassName}>
      <header className="panel__header">
        <div>
          <h3>{title}</h3>
          {description ? <p>{description}</p> : null}
        </div>

        {actions ? <div className="panel__actions">{actions}</div> : null}
      </header>

      <div className="panel__content">{children}</div>
    </section>
  )
}