interface MetricCardProps {
  label: string
  value: number | string
  hint: string
  tone?: 'default' | 'accent' | 'danger'
}

export function MetricCard({ label, value, hint, tone = 'default' }: MetricCardProps) {
  return (
    <article className={`metric-card metric-card--${tone}`}>
      <span className="metric-card__label">{label}</span>
      <strong className="metric-card__value">{value}</strong>
      <p className="metric-card__hint">{hint}</p>
    </article>
  )
}