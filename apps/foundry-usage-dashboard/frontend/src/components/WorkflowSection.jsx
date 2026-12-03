import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip,
} from 'recharts'
import { useI18n } from '../lib/i18n.jsx'
import { CAT, INK, fmt } from '../lib/theme.js'
import SankeyChart from './SankeyChart.jsx'
import RecentRuns from './RecentRuns.jsx'

function ratePill(rate) {
  const cls = rate >= 95 ? 'good' : rate >= 85 ? 'warn' : 'bad'
  return <span className={`pill ${cls}`}>{fmt.pct(rate)}</span>
}

export default function WorkflowSection({ data, runs, days }) {
  const { t } = useI18n()
  const steps = data.steps.map((s) => ({ ...s, label: s.op }))

  return (
    <>
      <div className="section-title">{t('workflowAnalytics')}</div>

      <div className="card">
        <h3>{t('workflowSankey')}</h3>
        <SankeyChart data={data.sankey} />
      </div>

      <div className="grid two-col" style={{ marginTop: 14 }}>
        <div className="card">
          <h3>{t('topPaths')}</h3>
          <table>
            <thead>
              <tr>
                <th>{t('path')}</th>
                <th className="num">{t('runs')}</th>
                <th className="num">{t('successRate')}</th>
                <th className="num">{t('latency')}</th>
                <th className="num">{t('avgTokens')}</th>
              </tr>
            </thead>
            <tbody>
              {data.topPaths.map((p, i) => (
                <tr key={i}>
                  <td>
                    <div className="path-steps">
                      {p.path.map((s, j) => (
                        <span key={j} style={{ display: 'contents' }}>
                          {j > 0 && <span className="arrow">→</span>}
                          <span className="step">{s}</span>
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="num">{fmt.int(p.runs)}</td>
                  <td className="num">{ratePill(p.successRate)}</td>
                  <td className="num">{fmt.ms(p.avgLatencyMs)}</td>
                  <td className="num">{fmt.compact(p.avgTokens)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div>
          <div className="card">
            <h3>{t('stepLatency')}</h3>
            <ResponsiveContainer width="100%" height={170}>
              <BarChart data={steps} layout="vertical" barCategoryGap="30%">
                <CartesianGrid stroke={INK.grid} horizontal={false} />
                <XAxis type="number" tickLine={false} axisLine={false}
                  tickFormatter={(v) => fmt.ms(v)} />
                <YAxis type="category" dataKey="label" width={100}
                  tickLine={false} axisLine={{ stroke: INK.grid }} />
                <Tooltip formatter={(v, name) => [fmt.ms(v), name]} />
                <Bar dataKey="avgMs" name={t('avg')} fill={CAT[0]}
                  radius={[0, 4, 4, 0]} maxBarSize={18} />
              </BarChart>
            </ResponsiveContainer>
            <div className="footnote">
              invoke_agent = end-to-end run · chat = LLM call · execute_tool = tool call
            </div>
          </div>

          <div className="card" style={{ marginTop: 14 }}>
            <h3>{t('agentTable')}</h3>
            <table>
              <thead>
                <tr>
                  <th>{t('agent')}</th>
                  <th className="num">{t('runs')}</th>
                  <th className="num">{t('users')}</th>
                  <th className="num">{t('successRate')}</th>
                  <th className="num">{t('latency')}</th>
                </tr>
              </thead>
              <tbody>
                {data.agents.map((a) => (
                  <tr key={a.agent}>
                    <td>{a.agent}</td>
                    <td className="num">{fmt.int(a.runs)}</td>
                    <td className="num">{fmt.int(a.users)}</td>
                    <td className="num">{ratePill(a.successRate)}</td>
                    <td className="num">{fmt.ms(a.avgLatencyMs)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      <RecentRuns runs={runs} days={days} />
    </>
  )
}
