import type { ReactNode } from 'react'

interface PageHeadingProps {
  eyebrow: string
  title: string
  description: string
  actions?: ReactNode
}

export function PageHeading({ eyebrow, title, description, actions }: PageHeadingProps) {
  return (
    <div className="page-heading">
      <div>
        <p className="eyebrow">{eyebrow}</p>
        <h2>{title}</h2>
        <p className="page-heading__description">{description}</p>
      </div>

      {actions ? <div className="page-heading__actions">{actions}</div> : null}
    </div>
  )
}