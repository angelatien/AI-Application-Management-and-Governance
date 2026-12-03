import { useEffect, useState } from 'react'
import { api } from '../lib/api.js'
import { useI18n } from '../lib/i18n.jsx'
import { fmt } from '../lib/theme.js'

// Mirrors LiveRunView.jsx's StepBadge — same visual language (badge.step-kind),
// guarded for tier === null since dashboard-sourced tool-only steps have no tier.
function StepBadge({ step, t }) {
  const tier = step.tier
    ? { small: t('tierSmall'), medium: t('tierMedium'), advanced: t('tierAdvanced') }[step.tier]
    : null
  let label = t('kindTool')
  if (step.kind === 'model') label = tier ? `${t('kindModel')}·${tier}` : t('kindModel')
  if (step.kind === 'tool+model') label = tier ? `${t('kindToolModel')}·${tier}` : t('kindToolModel')
  return <span className={`badge step-kind ${step.kind === 'tool' ? 'tool' : 'model'}`}>{label}</span>
}

function BudgetBar({ budget }) {
  const { t } = useI18n()
  if (!budget || !budget.limit) return null
  const over = budget.used > budget.limit
  const pct = Math.min(100, (budget.used / budget.limit) * 100)
  return (
    <div className="budget">
      <div className="row-between sub">
        <span>{t('budgetBar')}</span>
        <span>{fmt.compact(budget.used)} / {fmt.compact(budget.limit)}</span>
      </div>
      <div className="budget-track">
        <div className={`budget-fill${over ? ' over' : ''}`} style={{ width: pct + '%' }} />
      </div>
    </div>
  )
}

function StepRow({ step }) {
  const { t } = useI18n()
  return (
    <div className={`step-row ${step.status}`}>
      <StepBadge step={step} t={t} />
      <span className="step-name">{step.seq}·{step.name}</span>
      {step.rawName && step.rawName !== step.name && (
        <span className="sub step-tool">{step.rawName}</span>
      )}
      <span className="step-metrics">
        {fmt.dur(step.durationMs)}
        {' · '}
        {step.tokens == null ? '—' : fmt.compact(step.tokens)}
        {step.softLimit != null && (
          <> / {t('limitLabel')} {fmt.compact(step.softLimit)}</>
        )}
      </span>
      <span className="step-status">
        {step.status === 'failed' && `✗ ${t('failed')}`}
        {step.status === 'soft_exceeded' && `⚠ ${t('softExceeded')}`}
        {step.status === 'ok' && '✓'}
      </span>
    </div>
  )
}

function RunDetail({ operationId, days }) {
  const { t } = useI18n()
  const [detail, setDetail] = useState(null)
  const [err, setErr] = useState(null)

  useEffect(() => {
    let cancelled = false
    setDetail(null)
    setErr(null)
    api.runDetail(operationId, days)
      .then((d) => !cancelled && setDetail(d))
      .catch((e) => !cancelled && setErr(String(e.message || e)))
    return () => { cancelled = true }
  }, [operationId, days])

  if (err) return <div className="error-box">{err}</div>
  if (!detail) return <div className="loading">{t('loading')}</div>
  return (
    <div className="live-run">
      <BudgetBar budget={detail.budget} />
      {detail.steps.map((s) => <StepRow key={s.seq} step={s} />)}
      <div className="run-totals">
        <div><div className="sub">{t('totalTokens')}</div><strong>{fmt.compact(detail.totalTokens)}</strong></div>
        <div><div className="sub">{t('cost')}</div><strong>{fmt.usd(detail.estCost)}</strong></div>
        <div><div className="sub">{t('totalTime')}</div><strong>{fmt.dur(detail.durationMs)}</strong></div>
        <div>
          <div className="sub">{t('alerts')}</div>
          <strong>
            {detail.alerts > 0
              ? <span className="pill warn">{detail.alerts} {t('runAlerts')}</span>
              : '—'}
          </strong>
        </div>
      </div>
    </div>
  )
}

function statusPill(r, t) {
  if (r.status === 'failed') {
    return <span className="pill bad">{t('failed')}</span>
  }
  if (r.alerts > 0) {
    return <span className="pill warn">{r.alerts} {t('runAlerts')}</span>
  }
  return <span className="pill good">✓</span>
}

function RunRows({ r, days, open, onToggle }) {
  const { t } = useI18n()
  return (
    <>
      <tr onClick={onToggle} style={{ cursor: 'pointer' }}>
        <td>{String(r.startTime).slice(5, 16).replace('T', ' ')}</td>
        <td>{r.sop}</td>
        <td>{r.user}</td>
        <td className="num">{fmt.dur(r.durationMs)}</td>
        <td className="num">{fmt.compact(r.totalTokens)}</td>
        <td className="num">{fmt.usd(r.estCost)}</td>
        <td className="num">{statusPill(r, t)}</td>
      </tr>
      {open && (
        <tr>
          <td colSpan={7}>
            <RunDetail operationId={r.operationId} days={days} />
          </td>
        </tr>
      )}
    </>
  )
}

export default function RecentRuns({ runs, days }) {
  const { t } = useI18n()
  const [openId, setOpenId] = useState(null)
  if (!runs) return null
  return (
    <div className="card" style={{ marginTop: 14 }}>
      <h3>{t('recentRuns')}</h3>
      {runs.length === 0 && <div className="footnote">{t('noRuns')}</div>}
      {runs.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>{t('runTime')}</th>
              <th>{t('runSop')}</th>
              <th>{t('runUser')}</th>
              <th className="num">{t('runDuration')}</th>
              <th className="num">{t('tokens')}</th>
              <th className="num">{t('cost')}</th>
              <th className="num">{t('status')}</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <RunRows key={r.operationId} r={r} days={days}
                open={openId === r.operationId}
                onToggle={() => setOpenId(
                  openId === r.operationId ? null : r.operationId)} />
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
