import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, CartesianGrid,
  Tooltip, Legend, LineChart, Line,
} from 'recharts'
import { useI18n } from '../lib/i18n.jsx'
import { CAT, INK, fmt } from '../lib/theme.js'
import { useChartType } from '../lib/useChartType.js'
import ChartToggle from './ChartToggle.jsx'

function ratePill(rate) {
  const cls = rate >= 95 ? 'good' : rate >= 85 ? 'warn' : 'bad'
  return <span className={`pill ${cls}`}>{fmt.pct(rate)}</span>
}

// 三種呈現共用同一組軸線設定,只換標記型別
function TopUsersChart({ type, rows, ids, short }) {
  const axes = [
    <CartesianGrid key="g" stroke={INK.grid} vertical={false} />,
    <XAxis key="x" dataKey="label" tickLine={false} axisLine={{ stroke: INK.grid }} />,
  ]
  if (type === 'line') {
    return (
      <LineChart data={rows}>
        {axes}
        <YAxis tickLine={false} axisLine={false} width={48} tickFormatter={fmt.compact} />
        <Tooltip formatter={(v, name) => [fmt.int(v), short(name)]} />
        <Legend iconType="circle" iconSize={8} formatter={short} />
        {ids.map((id, i) => (
          <Line key={id} dataKey={id} stroke={CAT[i]} strokeWidth={2}
            dot={false} activeDot={{ r: 4 }} connectNulls />
        ))}
      </LineChart>
    )
  }
  if (type === 'share') {
    const pctRows = rows.map((r) => {
      const total = ids.reduce((s, id) => s + (r[id] || 0), 0)
      const out = { label: r.label }
      for (const id of ids) out[id] = total > 0 ? (100 * (r[id] || 0)) / total : 0
      return out
    })
    return (
      <BarChart data={pctRows} barCategoryGap="24%">
        {axes}
        <YAxis tickLine={false} axisLine={false} width={40} domain={[0, 100]}
          tickFormatter={(v) => `${v}%`} />
        <Tooltip formatter={(v, name) => [`${v.toFixed(1)}%`, short(name)]} />
        <Legend iconType="circle" iconSize={8} formatter={short} />
        {ids.map((id, i) => (
          <Bar key={id} dataKey={id} stackId="u" fill={CAT[i]} maxBarSize={26}
            radius={i === ids.length - 1 ? [4, 4, 0, 0] : 0} />
        ))}
      </BarChart>
    )
  }
  return (
    <BarChart data={rows} barCategoryGap="24%">
      {axes}
      <YAxis tickLine={false} axisLine={false} width={48} tickFormatter={fmt.compact} />
      <Tooltip formatter={(v, name) => [fmt.int(v), short(name)]} />
      <Legend iconType="circle" iconSize={8} formatter={short} />
      {ids.map((id, i) => (
        <Bar key={id} dataKey={id} stackId="u" fill={CAT[i]} maxBarSize={26}
          radius={i === ids.length - 1 ? [4, 4, 0, 0] : 0} />
      ))}
    </BarChart>
  )
}

export default function UsersSection({ data }) {
  const { t } = useI18n()
  const users = data.users
  const [chartType, setChartType] = useChartType('topUsersDaily', ['stacked', 'line', 'share'], 'stacked')
  const maxTokens = Math.max(1, ...users.map((u) => u.totalTokens))
  const top5 = users.filter((u) => u.userId !== 'unknown').slice(0, 5)
  const top5Ids = top5.map((u) => u.userId)

  // pivot daily rows -> one row per day, one column per top-5 user
  const byDay = new Map()
  for (const row of data.daily) {
    if (!top5Ids.includes(row.userId)) continue
    if (!byDay.has(row.day)) byDay.set(row.day, { day: row.day, label: fmt.date(row.day) })
    byDay.get(row.day)[row.userId] = row.tokens
  }
  const dailyPivot = [...byDay.values()].sort((a, b) => a.day.localeCompare(b.day))
  const short = (id) => id.split('@')[0]

  return (
    <>
      <div className="section-title">{t('userAnalytics')}</div>
      <div className="grid two-col">
        <div className="card">
          <h3>{t('userRanking')}</h3>
          <table>
            <thead>
              <tr>
                <th>{t('user')}</th>
                <th style={{ width: '38%' }}>{t('tokens')}</th>
                <th className="num">{t('cost')}</th>
              </tr>
            </thead>
            <tbody>
              {users.slice(0, 8).map((u) => (
                <tr key={u.userId}>
                  <td>{u.userId === 'unknown' ? <span className="muted">unknown</span> : short(u.userId)}</td>
                  <td>
                    <div className="bar-cell">
                      <div className="bar-track">
                        <div className="bar-fill" style={{ width: `${(100 * u.totalTokens) / maxTokens}%` }} />
                      </div>
                      <span style={{ minWidth: 52, textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                        {fmt.compact(u.totalTokens)}
                      </span>
                    </div>
                  </td>
                  <td className="num">{fmt.usd(u.estCost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card">
          <div className="card-head">
            <h3>{t('topUsersDaily')}</h3>
            <ChartToggle value={chartType} onChange={setChartType} options={[
              { value: 'stacked', label: t('chartStacked') },
              { value: 'line', label: t('chartLine') },
              { value: 'share', label: t('chartShare') },
            ]} />
          </div>
          <ResponsiveContainer width="100%" height={240}>
            {TopUsersChart({ type: chartType, rows: dailyPivot, ids: top5Ids, short })}
          </ResponsiveContainer>
        </div>
      </div>

      <div className="card" style={{ marginTop: 14 }}>
        <h3>{t('userTable')}</h3>
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>{t('user')}</th>
                <th className="num">{t('runs')}</th>
                <th className="num">{t('successRate')}</th>
                <th className="num">{t('toolCalls')}</th>
                <th className="num">{t('inputTokens')}</th>
                <th className="num">{t('outputTokens')}</th>
                <th className="num">{t('cost')}</th>
                <th className="num">{t('latency')}</th>
                <th>{t('agentsUsed')}</th>
                <th>{t('lastActive')}</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.userId}>
                  <td>{u.userId}</td>
                  <td className="num">{fmt.int(u.runs)}</td>
                  <td className="num">{ratePill(u.successRate)}</td>
                  <td className="num">{fmt.int(u.toolCalls)}</td>
                  <td className="num">{fmt.int(u.inputTokens)}</td>
                  <td className="num">{fmt.int(u.outputTokens)}</td>
                  <td className="num">{fmt.usd(u.estCost)}</td>
                  <td className="num">{fmt.ms(u.avgLatencyMs)}</td>
                  <td>{(u.agentsUsed || []).map((a) => <span className="chip" key={a}>{a}</span>)}</td>
                  <td className="muted">{String(u.lastActive || '').slice(0, 16).replace('T', ' ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}
