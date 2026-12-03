import { useCallback, useEffect, useState } from 'react'
import { researchApi } from '../lib/researchApi.js'
import { useI18n } from '../lib/i18n.jsx'
import LiveRunView from './LiveRunView.jsx'

const fmtTok = (n) => (n == null ? '—' : n.toLocaleString())

export default function ResearchSection() {
  const { t } = useI18n()
  const [sops, setSops] = useState([])
  const [runs, setRuns] = useState([])
  const [activeRunId, setActiveRunId] = useState(null)
  const [startError, setStartError] = useState(null)

  const reload = useCallback(() => {
    researchApi.runs().then(setRuns).catch(() => setRuns([]))
  }, [])

  useEffect(() => {
    researchApi.sops().then(setSops).catch(() => setSops([]))
    reload()
  }, [reload])

  const start = async (sopId) => {
    setStartError(null)
    try {
      const run = await researchApi.createRun(sopId)
      setActiveRunId(run.id)
      reload()
    } catch (e) {
      setStartError(e.status === 429 ? t('queueFull') : `${t('runFailedToStart')}: ${e.message}`)
    }
  }

  return (
    <>
      <div className="section-title">{t('research')}</div>
      <div className="card">
        {sops.map((s) => (
          <div key={s.id} className="research-sop">
            <div>
              <strong>{s.name}</strong>
              <div className="sub">
                {t('sopBudget')}: {fmtTok(s.budget)} tokens · {t('sopSteps')}: {s.steps.length}
              </div>
            </div>
            <button onClick={() => start(s.id)}>{t('runNow')}</button>
          </div>
        ))}
        {startError && <div className="error-box">{startError}</div>}

        {activeRunId && (
          <LiveRunView runId={activeRunId} onFinished={reload} />
        )}

        <div className="research-runs">
          <div className="row-between">
            <h3>{t('recentRuns')}</h3>
            <button onClick={reload}>{t('refresh')}</button>
          </div>
          <table>
            <thead>
              <tr>
                <th>{t('startTime')}</th><th>{t('status')}</th>
                <th>{t('totalTokens')}</th><th>{t('estCost')}</th>
                <th>{t('alerts')}</th><th>{t('artifacts')}</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id} onClick={() => setActiveRunId(r.id)} style={{ cursor: 'pointer' }}>
                  <td>{r.created_at ? new Date(r.created_at).toLocaleString() : '—'}</td>
                  <td>{t(`st_${r.status}`)}</td>
                  <td>{fmtTok(r.tokens_used)}</td>
                  <td>${(r.est_cost || 0).toFixed(4)}</td>
                  <td>{r.alerts || 0}</td>
                  <td>
                    {(r.artifacts || []).map((f) => (
                      <a key={f} href={researchApi.artifactUrl(r.id, f)}
                         onClick={(e) => e.stopPropagation()}>{f}</a>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}
