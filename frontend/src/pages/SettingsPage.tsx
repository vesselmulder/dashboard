import { useEffect, useState } from 'react'

import { StatusBadge } from '../components/StatusBadge'
import { DEFAULT_FARM_TYPES, FARM_TYPES_SETTING_KEY } from '../hooks/useFarmTypes'
import { api, getErrorMessage } from '../lib/api'

export function SettingsPage() {
  const [error, setError] = useState<string | null>(null)

  /* ── Telegram tutorial state ── */
  const [tgTutorialOpen, setTgTutorialOpen] = useState(false)

  /* ── Telegram state ── */
  const [tgEnabled, setTgEnabled] = useState(false)
  const [tgToken, setTgToken] = useState('')
  const [tgChatId, setTgChatId] = useState('')
  const [tgSaving, setTgSaving] = useState(false)
  const [tgTesting, setTgTesting] = useState(false)
  const [tgError, setTgError] = useState<string | null>(null)
  const [tgSuccess, setTgSuccess] = useState<string | null>(null)

  useEffect(() => {
    Promise.allSettled([
      api.getSetting('telegram_notify_enabled'),
      api.getSetting('telegram_bot_token'),
      api.getSetting('telegram_chat_id'),
    ]).then(([enabled, token, chatId]) => {
      if (enabled.status === 'fulfilled') setTgEnabled(enabled.value.valor === 'true')
      if (token.status === 'fulfilled') setTgToken(token.value.valor ?? '')
      if (chatId.status === 'fulfilled') setTgChatId(chatId.value.valor ?? '')
    })
  }, [])

  async function handleSaveTelegram() {
    setTgError(null)
    setTgSuccess(null)
    setTgSaving(true)
    try {
      await Promise.all([
        api.upsertSetting('telegram_notify_enabled', tgEnabled ? 'true' : 'false'),
        api.upsertSetting('telegram_bot_token', tgToken),
        api.upsertSetting('telegram_chat_id', tgChatId),
      ])
      setTgSuccess('Configurações salvas.')
    } catch (err) {
      setTgError(getErrorMessage(err))
    } finally {
      setTgSaving(false)
    }
  }

  async function handleTestTelegram() {
    setTgError(null)
    setTgSuccess(null)
    setTgTesting(true)
    try {
      await api.testTelegram(tgToken, tgChatId)
      setTgSuccess('Mensagem de teste enviada! Verifique seu Telegram.')
    } catch (err) {
      setTgError(getErrorMessage(err))
    } finally {
      setTgTesting(false)
    }
  }

  /* ── Farm types state ── */
  const [farmTypes, setFarmTypes] = useState<string[]>(DEFAULT_FARM_TYPES)
  const [newFarmType, setNewFarmType] = useState('')
  const [farmSaving, setFarmSaving] = useState(false)

  useEffect(() => {
    api.getSetting(FARM_TYPES_SETTING_KEY)
      .then((setting) => {
        if (setting.valor) {
          try {
            const parsed = JSON.parse(setting.valor)
            if (Array.isArray(parsed)) setFarmTypes(parsed)
          } catch { /* keep defaults */ }
        }
      })
      .catch(() => { /* setting doesn't exist yet */ })
  }, [])

  async function saveFarmTypes(updated: string[]) {
    setFarmSaving(true)
    try {
      await api.upsertSetting(FARM_TYPES_SETTING_KEY, JSON.stringify(updated))
      setFarmTypes(updated)
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setFarmSaving(false)
    }
  }

  function handleAddFarmType() {
    const trimmed = newFarmType.trim()
    if (!trimmed || farmTypes.some((t) => t.toLowerCase() === trimmed.toLowerCase())) return
    setNewFarmType('')
    void saveFarmTypes([...farmTypes, trimmed])
  }

  function handleRemoveFarmType(type: string) {
    void saveFarmTypes(farmTypes.filter((t) => t !== type))
  }

  /* ── Offattack default duration ── */
  const [offDuration, setOffDuration] = useState('12')
  const [offSaving, setOffSaving] = useState(false)
  const [offMsg, setOffMsg] = useState<string | null>(null)

  useEffect(() => {
    api.getSetting('offattack_default_duration_hours')
      .then((s) => { if (s.valor) setOffDuration(s.valor) })
      .catch(() => { /* sem setting ainda */ })
  }, [])

  async function handleSaveOffDuration() {
    setOffMsg(null)
    const value = Number(offDuration.replace(',', '.'))
    if (!(value > 0 && value <= 24)) {
      setOffMsg('Informe um valor entre 0 e 24 horas.')
      return
    }
    setOffSaving(true)
    try {
      await api.upsertSetting('offattack_default_duration_hours', String(value))
      setOffMsg('Duração padrão salva.')
    } catch (err) {
      setOffMsg(getErrorMessage(err))
    } finally {
      setOffSaving(false)
    }
  }

  /* ── Alterar código (self-service) ── */
  const [curCode, setCurCode] = useState('')
  const [newCode, setNewCode] = useState('')
  const [newCode2, setNewCode2] = useState('')
  const [codeSaving, setCodeSaving] = useState(false)
  const [codeMsg, setCodeMsg] = useState<string | null>(null)
  const [codeErr, setCodeErr] = useState<string | null>(null)

  async function handleChangeCode() {
    setCodeMsg(null)
    setCodeErr(null)
    if (newCode.length < 6) { setCodeErr('O novo código deve ter pelo menos 6 caracteres.'); return }
    if (newCode !== newCode2) { setCodeErr('A confirmação do novo código não confere.'); return }
    setCodeSaving(true)
    try {
      await api.changeCode(curCode, newCode)
      setCodeMsg('Código alterado com sucesso.')
      setCurCode(''); setNewCode(''); setNewCode2('')
    } catch (err) {
      setCodeErr(getErrorMessage(err))
    } finally {
      setCodeSaving(false)
    }
  }

  return (
    <div className="page-stack">
      {error ? (
        <section className="surface">
          <div className="context-note">
            <strong>Erro</strong>
            <p>{error}</p>
          </div>
        </section>
      ) : null}

      <section className="surface">
        <div className="surface__header">
          <div>
            <h2>Conta</h2>
          </div>
        </div>

        <div className="settings-grid">
          <article className="settings-card">
            <div className="settings-card__header">
              <span className="settings-card__eyebrow">Notificações</span>
              <StatusBadge label="Disponível" tone="success" />
            </div>
            <h2>Telegram</h2>
            <p>Receba alertas no Telegram quando um personagem morrer ou ficar offline.</p>

            <button
              type="button"
              onClick={() => setTgTutorialOpen((v) => !v)}
              style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', color: 'var(--accent)', fontSize: '13px', textAlign: 'left', marginTop: '4px', display: 'flex', alignItems: 'center', gap: '4px' }}
            >
              <span style={{ fontSize: '10px' }}>{tgTutorialOpen ? '▼' : '▶'}</span>
              Como configurar?
            </button>

            {tgTutorialOpen && (
              <div style={{ marginTop: '8px', fontSize: '13px', background: 'var(--accent-bg)', border: '1px solid var(--accent-border)', borderRadius: 'var(--radius-sm)', padding: '10px 12px' }}>
                <span style={{ display: 'block', fontWeight: 600, color: 'var(--text-h)', marginBottom: '6px', fontSize: '11.5px' }}>Passo a passo</span>
                <ol style={{ margin: 0, paddingLeft: '18px', lineHeight: '2' }}>
                  <li>Abra o Telegram e procure por <strong>@BotFather</strong></li>
                  <li>Envie o comando <code>/newbot</code> e siga as instruções para criar seu bot</li>
                  <li>O BotFather vai te enviar um <strong>token</strong> no formato <code>123456:ABC-xyz...</code> — copie ele</li>
                  <li>Abra uma conversa com o bot criado e envie qualquer mensagem (ex: <code>oi</code>)</li>
                  <li>Acesse no navegador: <code>https://api.telegram.org/bot&lt;SEU_TOKEN&gt;/getUpdates</code></li>
                  <li>No JSON retornado, copie o valor de <code>message.chat.id</code> — esse é o seu <strong>Chat ID</strong></li>
                  <li>Cole o Token e o Chat ID nos campos abaixo, clique em <strong>Testar</strong> e depois em <strong>Salvar</strong></li>
                </ol>
                <p style={{ margin: '8px 0 0', color: 'var(--text-muted)' }}>
                  Notificações enviadas: <strong style={{ fontWeight: 600 }}>💀 morreu</strong> e <strong style={{ fontWeight: 600 }}>⚠️ caiu (sem ser morte)</strong>. Certifique-se de que o toggle "Ativar notificações" está ligado.
                </p>
              </div>
            )}

            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', marginTop: '8px' }}>
              <label className="field" style={{ flexDirection: 'row', alignItems: 'center', gap: '10px' }}>
                <input type="checkbox" checked={tgEnabled} onChange={(e) => setTgEnabled(e.target.checked)} />
                <span>Ativar notificações de morte</span>
              </label>
              <label className="field">
                <span>Bot Token</span>
                <input type="text" value={tgToken} onChange={(e) => setTgToken(e.target.value)} placeholder="123456:ABC..." autoComplete="off" />
              </label>
              <label className="field">
                <span>Chat ID</span>
                <input type="text" value={tgChatId} onChange={(e) => setTgChatId(e.target.value)} placeholder="123456789" autoComplete="off" />
              </label>
              {tgError && <p style={{ color: 'var(--danger)', fontSize: '13px', margin: 0 }}>{tgError}</p>}
              {tgSuccess && <p style={{ color: 'var(--success)', fontSize: '13px', margin: 0 }}>{tgSuccess}</p>}
              <div className="settings-card__actions">
                <button type="button" className="button button--ghost" onClick={() => void handleTestTelegram()} disabled={tgTesting || !tgToken || !tgChatId}>
                  {tgTesting ? 'Testando...' : 'Testar'}
                </button>
                <button type="button" className="button" onClick={() => void handleSaveTelegram()} disabled={tgSaving}>
                  {tgSaving ? 'Salvando...' : 'Salvar'}
                </button>
              </div>
            </div>
          </article>

          <article className="settings-card">
            <div className="settings-card__header">
              <span className="settings-card__eyebrow">Dashboard</span>
              <StatusBadge label="Disponível" tone="success" />
            </div>
            <h2>Tipos de Farm</h2>
            <p>Gerencie os sub-tipos de farm disponíveis no sistema. Esses valores aparecem no cadastro de personagens e no Dashboard.</p>
            <div className="farm-types-list" style={{ marginTop: '8px' }}>
              {farmTypes.map((type) => (
                <div key={type} className="farm-type-tag">
                  <span>{type}</span>
                  <button type="button" onClick={() => handleRemoveFarmType(type)} disabled={farmSaving} title="Remover">×</button>
                </div>
              ))}
            </div>
            <div className="farm-types-add" style={{ marginTop: '10px' }}>
              <input
                type="text"
                placeholder="Novo tipo de farm..."
                value={newFarmType}
                onChange={(e) => setNewFarmType(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); handleAddFarmType() } }}
                disabled={farmSaving}
              />
              <button type="button" className="button" onClick={handleAddFarmType} disabled={farmSaving || !newFarmType.trim()}>
                Adicionar
              </button>
            </div>
          </article>

          <article className="settings-card">
            <div className="settings-card__header">
              <span className="settings-card__eyebrow">Automação</span>
              <StatusBadge label="Disponível" tone="success" />
            </div>
            <h2>Duração do offattack</h2>
            <p>Tempo padrão (em horas) do offattack para todas as contas. Cada conta pode ter um valor próprio no cadastro do personagem.</p>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', marginTop: '8px' }}>
              <label className="field">
                <span>Horas (0–24)</span>
                <input type="number" min="0.5" max="24" step="0.5" value={offDuration} onChange={(e) => setOffDuration(e.target.value)} />
              </label>
              {offMsg && <p style={{ color: 'var(--text-muted)', fontSize: '13px', margin: 0 }}>{offMsg}</p>}
              <div className="settings-card__actions">
                <button type="button" className="button" onClick={() => void handleSaveOffDuration()} disabled={offSaving}>
                  {offSaving ? 'Salvando...' : 'Salvar'}
                </button>
              </div>
            </div>
          </article>

          <article className="settings-card">
            <div className="settings-card__header">
              <span className="settings-card__eyebrow">Segurança</span>
              <StatusBadge label="Disponível" tone="success" />
            </div>
            <h2>Alterar meu código</h2>
            <p>Troque o código de acesso definido pelo administrador. Após a troca, o código antigo deixa de funcionar.</p>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', marginTop: '8px' }}>
              <label className="field">
                <span>Código atual</span>
                <input type="password" value={curCode} onChange={(e) => setCurCode(e.target.value)} autoComplete="off" />
              </label>
              <label className="field">
                <span>Novo código (mín. 6)</span>
                <input type="password" value={newCode} onChange={(e) => setNewCode(e.target.value)} autoComplete="new-password" />
              </label>
              <label className="field">
                <span>Confirmar novo código</span>
                <input type="password" value={newCode2} onChange={(e) => setNewCode2(e.target.value)} autoComplete="new-password" />
              </label>
              {codeErr && <p style={{ color: 'var(--danger)', fontSize: '13px', margin: 0 }}>{codeErr}</p>}
              {codeMsg && <p style={{ color: 'var(--success)', fontSize: '13px', margin: 0 }}>{codeMsg}</p>}
              <div className="settings-card__actions">
                <button type="button" className="button" onClick={() => void handleChangeCode()} disabled={codeSaving || !curCode || !newCode}>
                  {codeSaving ? 'Alterando...' : 'Alterar código'}
                </button>
              </div>
            </div>
          </article>
        </div>
      </section>
    </div>
  )
}
