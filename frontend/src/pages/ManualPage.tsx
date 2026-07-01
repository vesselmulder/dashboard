import { PageHeader } from '../components/PageHeader'
import { manualParts, type ManualBlock, type ManualSection } from '../data/manual'

function ManualBlockView({ block }: { block: ManualBlock }) {
  switch (block.tipo) {
    case 'paragrafo':
      return <p className="manual-p">{block.texto}</p>
    case 'lista':
      return (
        <ul className="manual-list">
          {block.itens.map((item, i) => (
            <li key={i}>{item}</li>
          ))}
        </ul>
      )
    case 'passos':
      return (
        <ol className="manual-steps">
          {block.itens.map((item, i) => (
            <li key={i}>{item}</li>
          ))}
        </ol>
      )
    case 'campos':
      return (
        <dl className="manual-fields">
          {block.itens.map((field, i) => (
            <div key={i} className="manual-field">
              <dt>{field.rotulo}</dt>
              <dd>{field.descricao}</dd>
            </div>
          ))}
        </dl>
      )
    case 'nota':
      return (
        <div className="manual-note">
          {block.titulo && <strong>{block.titulo}</strong>}
          <p>{block.texto}</p>
        </div>
      )
    default:
      return null
  }
}

function ManualSectionView({ section }: { section: ManualSection }) {
  return (
    <details className="manual-section" id={section.id}>
      <summary className="manual-section__summary">
        <span className="manual-section__title">{section.titulo}</span>
        {section.resumo && <span className="manual-section__hint">{section.resumo}</span>}
      </summary>
      <div className="manual-section__body">
        {section.blocos.map((block, i) => (
          <ManualBlockView key={i} block={block} />
        ))}
      </div>
    </details>
  )
}

export function ManualPage() {
  function openAndScroll(event: React.MouseEvent<HTMLAnchorElement>, id: string) {
    event.preventDefault()
    const target = document.getElementById(id)
    if (!target) return
    if (target instanceof HTMLDetailsElement) target.open = true
    target.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="Ajuda"
        title="Manual do usuário"
        description="Guia completo de uso do site e do agente local. Clique em uma seção do índice para abri-la."
      />

      <nav className="manual-toc surface" aria-label="Índice do manual">
        {manualParts.map((part) => (
          <div key={part.id} className="manual-toc__group">
            <a
              href={`#${part.id}`}
              className="manual-toc__part"
              onClick={(e) => openAndScroll(e, part.id)}
            >
              {part.titulo}
            </a>
            <ul>
              {part.secoes.map((section) => (
                <li key={section.id}>
                  <a href={`#${section.id}`} onClick={(e) => openAndScroll(e, section.id)}>
                    {section.titulo}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>

      {manualParts.map((part) => (
        <section key={part.id} className="manual-part" id={part.id}>
          <div className="manual-part__header">
            <h2>{part.titulo}</h2>
            <p>{part.descricao}</p>
          </div>
          <div className="manual-part__sections">
            {part.secoes.map((section) => (
              <ManualSectionView key={section.id} section={section} />
            ))}
          </div>
        </section>
      ))}
    </div>
  )
}
