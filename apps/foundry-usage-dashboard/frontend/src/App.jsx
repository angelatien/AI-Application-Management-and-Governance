import { useEffect, useState } from 'react'
import { api } from './lib/api.js'
import { useI18n } from './lib/i18n.jsx'
import KpiRow from './components/KpiRow.jsx'
import OverviewSection from './components/OverviewSection.jsx'
import UsersSection from './components/UsersSection.jsx'
import WorkflowSection from './components/WorkflowSection.jsx'
import ConversationsSection from './components/ConversationsSection.jsx'
import ResearchSection from './components/ResearchSection.jsx'
import { researchApi } from './lib/researchApi.js'

export default function App() {
  const { t, lang, setLang } = useI18n()
  const [days, setDays] = useState(7)
  const [meta, setMeta] = useState(null)
  const [overview, setOverview] = useState(null)
  const [users, setUsers] = useState(null)
  const [workflows, setWorkflows] = useState(null)
  const [conversations, setConversations] = useState(null)
  const [runs, setRuns] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.meta().then(setMeta).catch(() => setMeta({ mode: 'unknown' }))
  }, [])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    Promise.all([
      api.overview(days), api.users(days), api.workflows(days),
      api.conversations(days), api.runs(days),
    ])
      .then(([o, u, w, c, r]) => {
        if (cancelled) return
        setOverview(o)
        setUsers(u)
        setWorkflows(w)
        setConversations(c)
        setRuns(r)
      })
      .catch((e) => !cancelled && setError(String(e.message || e)))
      .finally(() => !cancelled && setLoading(false))
    return () => { cancelled = true }
  }, [days])

  return (
    <div className="app">
      <div className="header">
        <div>
          <h1>{t('title')}</h1>
          <div className="sub">{t('subtitle')}</div>
        </div>
        <div className="controls">
          {meta && (
            <span className={`badge ${meta.mode === 'live' ? 'live' : 'demo'}`}>
              {meta.mode === 'live' ? t('liveBadge') : t('demoBadge')}
            </span>
          )}
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>{t('days7')}</option>
            <option value={14}>{t('days14')}</option>
            <option value={30}>{t('days30')}</option>
          </select>
          <div className="toggle">
            <button className={lang === 'zh' ? 'active' : ''} onClick={() => setLang('zh')}>中文</button>
            <button className={lang === 'en' ? 'active' : ''} onClick={() => setLang('en')}>EN</button>
          </div>
        </div>
      </div>

      {error && <div className="error-box">{t('error')}\n{error}</div>}
      {loading && <div className="loading">{t('loading')}</div>}

      {!loading && !error && overview && (
        <>
          <KpiRow totals={overview.totals} />
          <OverviewSection overview={overview} />
          {users && <UsersSection data={users} />}
          {workflows && <WorkflowSection data={workflows} runs={runs} days={days} />}
          {conversations && <ConversationsSection data={conversations} />}
          {researchApi.enabled() && <ResearchSection />}
        </>
      )}
    </div>
  )
}
