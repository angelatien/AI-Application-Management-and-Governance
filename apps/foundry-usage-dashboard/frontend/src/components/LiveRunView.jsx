import { useEffect, useRef, useState } from 'react'
import { researchApi } from '../lib/researchApi.js'
import { useI18n } from '../lib/i18n.jsx'

const TERMINAL = new Set(['succeeded', 'failed', 'budget_exceeded', 'interrupted'])
const fmtTok = (n) => (n == null ? '—' : n.toLocaleString())
const fmtDur = (ms, t, lang) => {
  if (!ms) return '—'
  const s = Math.round(ms / 1000)
  const min = Math.floor(s / 60)
  const sec = s % 60
  // en: "2m 30s" (no space before unit) · zh: "2 分 30 秒" (space before unit)
  const glue = lang === 'en' ? '' : ' '
  if (s >= 60) return `${min}${glue}${t('durMin')} ${sec}${glue}${t('durSec')}`
  return `${s}${glue}${t('durSec')}`
}

function StepBadge({ step, t }) {
  // research-app steps pick either a tier or an explicit Foundry deployment
  // (step.model, tier null) — show whichever is set instead of "·undefined".
  const tier = { small: t('tierSmall'), medium: t('tierMedium'), advanced: t('tierAdvanced') }[step.tier]
  const suffix = tier || step.model
  let label = t('kindTool')
  if (step.kind === 'model') label = suffix ? `${t('kindModel')}·${suffix}` : t('kindModel')
  if (step.kind === 'tool+model') label = suffix ? `${t('kindToolModel')}·${suffix}` : t('kindToolModel')
  return <span className={`badge step-kind ${step.kind === 'tool' ? 'tool' : 'model'}`}>{label}</span>
}

export default function LiveRunView({ runId, onFinished }) {
  const { t, lang } = useI18n()
  const [run, setRun] = useState(null)
  const [polling, setPolling] = useState(false)
  const esRef = useRef(null)
  const pollRef = useRef(null)
  const doneRef = useRef(false)

  useEffect(() => {
    doneRef.current = false
    setRun(null)
    setPolling(false)

    const finish = () => {
      if (!doneRef.current) { doneRef.current = true; onFinished && onFinished() }
    }
    const apply = (r) => {
      setRun(r)
      if (TERMINAL.has(r.status)) { cleanup(); finish() }
    }
    const startPolling = () => {
      setPolling(true)
      pollRef.current = setInterval(() => {
        researchApi.run(runId).then(apply).catch(() => {})
      }, 3000)
    }
    const cleanup = () => {
      if (esRef.current) { esRef.current.close(); esRef.current = null }
      if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null }
    }

    const es = new EventSource(researchApi.eventsUrl(runId))
    esRef.current = es
    es.onmessage = (ev) => { try { apply(JSON.parse(ev.data).run) } catch { /* skip */ } }
    es.onerror = () => {
      es.close(); esRef.current = null
      if (!doneRef.current && !pollRef.current) startPolling()
    }
    return cleanup
  }, [runId])   // eslint-disable-line react-hooks/exhaustive-deps

  if (!run) return <div className="loading">{t('loading')}</div>

  const over = run.budget_limit && run.tokens_used > run.budget_limit
  const pct = run.budget_limit
    ? Math.min(100, (run.tokens_used / run.budget_limit) * 100) : 0

  return (
    <div className="live-run">
      <div className="row-between">
        <h3>{run.sop_name}</h3>
        <div className="sub">{run.user} · {new Date(run.created_at).toLocaleString()}
          {polling && <span className="badge demo"> {t('connectionLost')}</span>}
        </div>
      </div>

      <div className="budget">
        <div className="row-between sub">
          <span>{t('budgetBar')}</span>
          <span>{fmtTok(run.tokens_used)} / {fmtTok(run.budget_limit)}</span>
        </div>
        <div className="budget-track">
          <div className={`budget-fill${over ? ' over' : ''}`} style={{ width: `${pct}%` }} />
        </div>
      </div>

      {run.steps.map((s) => (
        <div key={s.seq} className={`step-row ${s.status}`}>
          <StepBadge step={s} t={t} />
          <span className="step-name">{s.seq}·{s.name}</span>
          {s.tool && <span className="sub step-tool">{s.tool}</span>}
          <span className="step-metrics">
            {fmtDur(s.duration_ms, t, lang)} · {fmtTok(s.tokens)} / {fmtTok(s.hard_limit)}
          </span>
          <span className="step-status">
            {s.status === 'ok' && '✓'}
            {s.status === 'soft_exceeded' && `⚠ ${t('softExceeded')}`}
            {s.status === 'hard_exceeded' && `⛔ ${t('hardExceeded')}`}
            {s.status === 'failed' && `✗ ${t('stepFailed')}`}
          </span>
        </div>
      ))}

      {run.error && <div className="error-box">{run.error}</div>}

      <div className="run-totals">
        <div><div className="sub">{t('totalTokens')}</div><strong>{fmtTok(run.tokens_used)}</strong></div>
        <div><div className="sub">{t('estCost')}</div><strong>${(run.est_cost || 0).toFixed(4)}</strong></div>
        <div><div className="sub">{t('totalTime')}</div><strong>{fmtDur(run.started_at && run.finished_at
          ? new Date(run.finished_at) - new Date(run.started_at) : null, t, lang)}</strong></div>
        <div><div className="sub">{t('alerts')}</div><strong>{run.alerts || 0}</strong></div>
      </div>
    </div>
  )
}
