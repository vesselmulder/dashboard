import { useEffect, useRef, useState } from 'react'

import { StatusBadge } from '../components/StatusBadge'
import { useAuth } from '../contexts/useAuth'
import { API_BASE_URL, api, getErrorMessage } from '../lib/api'
import type { AgentDownloadInfo } from '../types/api'

function formatSize(bytes?: number) {
  if (!bytes) return '—'
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatDate(iso?: string | null) {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString('pt-BR')
  } catch {
    return iso
  }
}

export function DownloadPage() {
  const { isAdmin } = useAuth()
  const [info, setInfo] = useState<AgentDownloadInfo | null>(null)
  const [loading, setLoading] = useState(true)

  /* upload (admin) */
  const fileRef = useRef<HTMLInputElement>(null)
  const [version, setVersion] = useState('')
  const [uploading, setUploading] = useState(false)
  const [uploadMsg, setUploadMsg] = useState<string | null>(null)
  const [uploadErr, setUploadErr] = useState<string | null>(null)

  function loadInfo() {
    setLoading(true)
    api.getAgentDownloadInfo()
      .then(setInfo)
      .catch(() => setInfo({ available: false }))
      .finally(() => setLoading(false))
  }

  useEffect(loadInfo, [])

  async function handleUpload() {
    setUploadMsg(null)
    setUploadErr(null)
    const file = fileRef.current?.files?.[0]
    if (!file) {
      setUploadErr('Selecione o arquivo Dashboard.exe.')
      return
    }
    setUploading(true)
    try {
      await api.uploadAgentBinary(file, version.trim() || undefined)
      setUploadMsg('Agente publicado com sucesso.')
      if (fileRef.current) fileRef.current.value = ''
      setVersion('')
      loadInfo()
    } catch (err) {
      setUploadErr(getErrorMessage(err))
    } finally {
      setUploading(false)
    }
  }

  const available = info?.available

  return (
    <div className="page-stack">
      <section className="surface">
        <div className="surface__header">
          <div>
            <h2>Baixar o agente (Windows)</h2>
          </div>
        </div>

        <div className="settings-grid">
          <article className="settings-card">
            <div className="settings-card__header">
              <span className="settings-card__eyebrow">Aplicativo</span>
              <StatusBadge
                label={available ? 'Disponível' : 'Indisponível'}
                tone={available ? 'success' : 'warning'}
              />
            </div>
            <h2>Dashboard</h2>
            <p>
              O agente roda na sua máquina (Windows), faz login automático e reloga as contas conforme os
              gatilhos. Não precisa configurar URL — basta abrir e entrar com seu apelido e código.
            </p>

            {loading ? (
              <p style={{ color: 'var(--text-muted)' }}>Carregando…</p>
            ) : available ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', marginTop: '8px' }}>
                <div style={{ fontSize: '13px', color: 'var(--text-muted)' }}>
                  Versão: <strong>{info?.version || '—'}</strong> · Tamanho: <strong>{formatSize(info?.size)}</strong>
                  <br />Publicado em: {formatDate(info?.uploaded_at)}
                </div>
                <a className="button" href={`${API_BASE_URL}/downloads/agent`} download>
                  ⬇ Baixar agente (Windows)
                </a>
              </div>
            ) : (
              <p style={{ color: 'var(--warning, #F59E0B)' }}>
                O agente ainda não foi publicado. {isAdmin ? 'Use o card ao lado para enviar o .exe.' : 'Aguarde o administrador publicar.'}
              </p>
            )}
          </article>

          <article className="settings-card">
            <div className="settings-card__header">
              <span className="settings-card__eyebrow">Como usar</span>
              <StatusBadge label="Guia" tone="neutral" />
            </div>
            <h2>Primeiros passos</h2>
            <ol style={{ margin: '8px 0 0', paddingLeft: '18px', lineHeight: '2', fontSize: '13px' }}>
              <li>Baixe e execute o <strong>Dashboard.exe</strong>.</li>
              <li>Entre com seu <strong>apelido</strong> e <strong>código</strong> (os mesmos do site).</li>
              <li>Na aba <strong>Jogo &amp; Conexão</strong>, aponte o <strong>.exe do jogo</strong>.</li>
              <li>Em <strong>Cadastro de Contas</strong>, preencha a <strong>senha</strong> de cada conta.</li>
              <li>Clique em <strong>Iniciar agente</strong>. Pronto — ele cuida do relog.</li>
            </ol>
            <p style={{ marginTop: '8px', color: 'var(--text-muted)', fontSize: '12.5px' }}>
              As senhas ficam só na sua máquina (cifradas pelo Windows) — nunca são enviadas ao servidor.
            </p>
          </article>

          {isAdmin && (
            <article className="settings-card">
              <div className="settings-card__header">
                <span className="settings-card__eyebrow">Admin</span>
                <StatusBadge label="Somente admin" tone="neutral" />
              </div>
              <h2>Publicar nova versão</h2>
              <p>Envie o <code>Dashboard.exe</code> gerado por <code>agent/build-gui.bat</code>.</p>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', marginTop: '8px' }}>
                <label className="field">
                  <span>Arquivo (.exe)</span>
                  <input ref={fileRef} type="file" accept=".exe" />
                </label>
                <label className="field">
                  <span>Versão (opcional)</span>
                  <input type="text" value={version} onChange={(e) => setVersion(e.target.value)} placeholder="ex.: 1.0.0" />
                </label>
                {uploadErr && <p style={{ color: 'var(--danger)', fontSize: '13px', margin: 0 }}>{uploadErr}</p>}
                {uploadMsg && <p style={{ color: 'var(--success)', fontSize: '13px', margin: 0 }}>{uploadMsg}</p>}
                <div className="settings-card__actions">
                  <button type="button" className="button" onClick={() => void handleUpload()} disabled={uploading}>
                    {uploading ? 'Enviando…' : 'Publicar agente'}
                  </button>
                </div>
              </div>
            </article>
          )}
        </div>
      </section>
    </div>
  )
}
