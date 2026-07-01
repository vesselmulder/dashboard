interface EmptyStateProps {
  title: string
  description: string
  compact?: boolean
  eyebrow?: string
  tone?: 'neutral' | 'accent' | 'info' | 'logistics'
}

export function EmptyState({
  title,
  description,
  compact = false,
  eyebrow = 'Sem dados',
  tone = 'neutral',
}: EmptyStateProps) {
  const className = compact ? `empty-state empty-state--compact empty-state--${tone}` : `empty-state empty-state--${tone}`

  return (
    <div className={className}>
      <div className="empty-state__visual" aria-hidden="true">
        <span className="empty-state__visual-bar" />
        <span className="empty-state__visual-bar" />
        <span className="empty-state__visual-bar" />
      </div>

      <div className="empty-state__body">
        <span className="empty-state__eyebrow">{eyebrow}</span>
        <strong>{title}</strong>
        <p>{description}</p>
      </div>
    </div>
  )
}