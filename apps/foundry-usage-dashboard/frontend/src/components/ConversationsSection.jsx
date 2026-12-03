import { useEffect, useState } from 'react'
import { useI18n } from '../lib/i18n.jsx'
import { getKnowledgeActivity, knowledgeBaseEnabled } from '../lib/knowledgeApi.js'

function preview(text, max = 90) {
  const flat = (text || '').replace(/\s+/g, ' ').trim()
  return flat.length > max ? `${flat.slice(0, max)}…` : flat
}

// fetch_log.outcome -> pill style + label. See apps/knowledge-base/backend/app/schema.sql
// for the full outcome enum.
function badgeForOutcome(outcome, t) {
  switch (outcome) {
    case 'kb_hit_fresh':
      return { cls: 'good', label: t('kbHitFresh') }
    case 'kb_hit_stale_served':
      return { cls: 'warn', label: t('kbHitStale') }
    case 'scraped_new':
    case 'scraped_refresh':
      return { cls: 'info', label: t('kbScraped') }
    case 'scrape_failed':
      return { cls: 'bad', label: t('kbFailed') }
    default:
      return null
  }
}

// Looks up the knowledge-base source for one conversation the first time its
// row is expanded (not eagerly for all rows, to avoid firing dozens of
// requests against the KnowledgeBase service on every page load).
function SourceBadge({ runId, requested }) {
  const { t } = useI18n()
  const [status, setStatus] = useState('idle') // idle | loading | done
  const [badge, setBadge] = useState(null)

  useEffect(() => {
    if (!requested || status !== 'idle' || !knowledgeBaseEnabled() || !runId) return
    let cancelled = false
    setStatus('loading')
    getKnowledgeActivity(runId)
      .then((rows) => !cancelled && setBadge(rows[0] ? badgeForOutcome(rows[0].outcome, t) : null))
      .catch(() => !cancelled && setBadge(null))
      .finally(() => !cancelled && setStatus('done'))
    return () => { cancelled = true }
  }, [requested, runId, status, t])

  if (!knowledgeBaseEnabled() || !runId) return null
  if (status === 'loading') return <span className="pill">{t('kbChecking')}</span>
  if (!badge) return null
  return <span className={`pill ${badge.cls}`}>{badge.label}</span>
}

function ConversationItem({ c }) {
  const { t } = useI18n()
  const [opened, setOpened] = useState(false)

  return (
    <details className="conv-item" onToggle={(e) => setOpened(e.target.open)}>
      <summary>
        <span className={`pill ${c.ok ? 'good' : 'bad'}`}>{c.agent || '—'}</span>
        <SourceBadge runId={c.runId} requested={opened} />
        <span className="conv-q-preview">
          {preview(c.question) || <span className="muted">({t('question')} —)</span>}
        </span>
        <span className="conv-time">
          {c.userId !== 'unknown' && `${c.userId} · `}
          {c.timestamp}
        </span>
      </summary>
      <div className="conv-body">
        <div className="conv-turn">
          <div className="conv-role">{t('question')}</div>
          <div className="conv-text">{c.question || '—'}</div>
        </div>
        <div className="conv-turn">
          <div className="conv-role">{t('answer')}</div>
          <div className="conv-text">{c.answer || '—'}</div>
        </div>
      </div>
    </details>
  )
}

export default function ConversationsSection({ data }) {
  const { t } = useI18n()
  const items = data?.conversations || []

  return (
    <>
      <div className="section-title">{t('conversations')}</div>
      <div className="card">
        <div className="footnote" style={{ marginTop: 0, marginBottom: 12 }}>
          {t('conversationsHint')}
        </div>
        {items.length === 0 ? (
          <div className="muted">{t('noConversations')}</div>
        ) : (
          <div className="conv-list">
            {items.map((c, i) => (
              <ConversationItem c={c} key={`${c.timestamp}-${i}`} />
            ))}
          </div>
        )}
      </div>
    </>
  )
}
