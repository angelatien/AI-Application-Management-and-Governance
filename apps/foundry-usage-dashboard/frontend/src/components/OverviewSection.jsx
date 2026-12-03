import {
  ResponsiveContainer, ComposedChart, Line, Bar, XAxis, YAxis,
  CartesianGrid, Tooltip, Legend, AreaChart, Area, BarChart, LineChart,
} from 'recharts'
import { useI18n } from '../lib/i18n.jsx'
import { CAT, INK, STATUS, fmt } from '../lib/theme.js'
import { useChartType } from '../lib/useChartType.js'
import ChartToggle from './ChartToggle.jsx'

// 共用的軸/格線設定,確保切換圖型時視覺一致。
// 回傳陣列而非 <>fragment</>:Recharts 靠 React.Children 掃描子元素型別,
// 陣列會被攤平、fragment 不會(包 fragment 軸線會整組消失)。
function commonAxes(widthY = 44) {
  return [
    <CartesianGrid key="g" stroke={INK.grid} vertical={false} />,
    <XAxis key="x" dataKey="label" tickLine={false} axisLine={{ stroke: INK.grid }} />,
    <YAxis key="y" tickLine={false} axisLine={false} width={widthY} tickFormatter={fmt.compact} />,
  ]
}

function RunsChart({ type, daily, t }) {
  const tooltip = <Tooltip formatter={(v, name) => [fmt.int(v), name]} />
  const legend = <Legend iconType="circle" iconSize={8} />
  if (type === 'line') {
    return (
      <LineChart data={daily}>
        {commonAxes()}
        {tooltip}
        {legend}
        <Line dataKey="runs" name={t('runs')} stroke={CAT[0]} strokeWidth={2}
          dot={false} activeDot={{ r: 4 }} />
        <Line dataKey="okRuns" name={t('okRuns')} stroke={STATUS.good} strokeWidth={2}
          dot={false} activeDot={{ r: 4 }} />
      </LineChart>
    )
  }
  if (type === 'stacked') {
    const rows = daily.map((d) => ({ ...d, failedRuns: Math.max(0, (d.runs || 0) - (d.okRuns || 0)) }))
    return (
      <BarChart data={rows} barCategoryGap="28%">
        {commonAxes()}
        {tooltip}
        {legend}
        <Bar dataKey="okRuns" name={t('okRuns')} stackId="r" fill={STATUS.good} maxBarSize={26} />
        <Bar dataKey="failedRuns" name={t('failedRuns')} stackId="r" fill={STATUS.critical}
          maxBarSize={26} radius={[4, 4, 0, 0]} />
      </BarChart>
    )
  }
  return (
    <ComposedChart data={daily} barCategoryGap="28%">
      {commonAxes()}
      {tooltip}
      {legend}
      <Bar dataKey="runs" name={t('runs')} fill={CAT[0]} radius={[4, 4, 0, 0]} maxBarSize={26} />
      <Line dataKey="okRuns" name={t('okRuns')} stroke={STATUS.good} strokeWidth={2}
        dot={false} activeDot={{ r: 4 }} />
    </ComposedChart>
  )
}

function TokensChart({ type, daily, t }) {
  const tooltip = <Tooltip formatter={(v, name) => [fmt.int(v), name]} />
  const legend = <Legend iconType="circle" iconSize={8} />
  if (type === 'bar') {
    return (
      <BarChart data={daily} barCategoryGap="28%">
        {commonAxes(48)}
        {tooltip}
        {legend}
        <Bar dataKey="inputTokens" name={t('inputTokens')} stackId="tok" fill={CAT[0]} maxBarSize={26} />
        <Bar dataKey="outputTokens" name={t('outputTokens')} stackId="tok" fill={CAT[1]}
          maxBarSize={26} radius={[4, 4, 0, 0]} />
      </BarChart>
    )
  }
  if (type === 'line') {
    return (
      <LineChart data={daily}>
        {commonAxes(48)}
        {tooltip}
        {legend}
        <Line dataKey="inputTokens" name={t('inputTokens')} stroke={CAT[0]} strokeWidth={2}
          dot={false} activeDot={{ r: 4 }} />
        <Line dataKey="outputTokens" name={t('outputTokens')} stroke={CAT[1]} strokeWidth={2}
          dot={false} activeDot={{ r: 4 }} />
      </LineChart>
    )
  }
  return (
    <AreaChart data={daily}>
      {commonAxes(48)}
      {tooltip}
      {legend}
      <Area dataKey="inputTokens" name={t('inputTokens')} stackId="tok"
        stroke={CAT[0]} strokeWidth={2} fill={CAT[0]} fillOpacity={0.18} />
      <Area dataKey="outputTokens" name={t('outputTokens')} stackId="tok"
        stroke={CAT[1]} strokeWidth={2} fill={CAT[1]} fillOpacity={0.18} />
    </AreaChart>
  )
}

export default function OverviewSection({ overview }) {
  const { t } = useI18n()
  const daily = overview.daily.map((d) => ({ ...d, label: fmt.date(d.day) }))
  const [runsType, setRunsType] = useChartType('dailyRuns', ['barline', 'line', 'stacked'], 'barline')
  const [tokType, setTokType] = useChartType('dailyTokens', ['area', 'bar', 'line'], 'area')

  return (
    <>
      <div className="section-title">{t('overview')}</div>
      <div className="grid two-col">
        <div className="card">
          <div className="card-head">
            <h3>{t('dailyRuns')}</h3>
            <ChartToggle value={runsType} onChange={setRunsType} options={[
              { value: 'barline', label: t('chartBarLine') },
              { value: 'line', label: t('chartLine') },
              { value: 'stacked', label: t('chartStacked') },
            ]} />
          </div>
          <ResponsiveContainer width="100%" height={240}>
            {RunsChart({ type: runsType, daily, t })}
          </ResponsiveContainer>
        </div>

        <div className="card">
          <div className="card-head">
            <h3>{t('dailyTokens')}</h3>
            <ChartToggle value={tokType} onChange={setTokType} options={[
              { value: 'area', label: t('chartArea') },
              { value: 'bar', label: t('chartBar') },
              { value: 'line', label: t('chartLine') },
            ]} />
          </div>
          <ResponsiveContainer width="100%" height={240}>
            {TokensChart({ type: tokType, daily, t })}
          </ResponsiveContainer>
        </div>
      </div>

      <div className="card" style={{ marginTop: 14 }}>
        <h3>{t('modelUsage')}</h3>
        <table>
          <thead>
            <tr>
              <th>{t('model')}</th>
              <th className="num">{t('calls')}</th>
              <th className="num">{t('inputTokens')}</th>
              <th className="num">{t('outputTokens')}</th>
              <th className="num">{t('cost')}</th>
            </tr>
          </thead>
          <tbody>
            {overview.models.map((m) => (
              <tr key={m.model}>
                <td>{m.model}</td>
                <td className="num">{fmt.int(m.calls)}</td>
                <td className="num">{fmt.int(m.inputTokens)}</td>
                <td className="num">{fmt.int(m.outputTokens)}</td>
                <td className="num">{fmt.usd(m.estCost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
