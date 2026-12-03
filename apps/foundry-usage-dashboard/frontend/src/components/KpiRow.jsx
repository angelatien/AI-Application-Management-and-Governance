import { useI18n } from '../lib/i18n.jsx'
import { fmt } from '../lib/theme.js'

export default function KpiRow({ totals }) {
  const { t } = useI18n()
  const items = [
    { label: t('activeUsers'), value: fmt.int(totals.activeUsers) },
    { label: t('totalRuns'), value: fmt.int(totals.runs) },
    { label: t('successRate'), value: fmt.pct(totals.successRate) },
    { label: t('totalTokens'), value: fmt.compact(totals.totalTokens) },
    { label: t('estCost'), value: fmt.usd(totals.estCost) },
    {
      label: t('avgLatency'),
      value: fmt.ms(totals.avgLatencyMs),
      hint: `${t('p95')} ${fmt.ms(totals.p95LatencyMs)}`,
    },
  ]
  return (
    <div className="grid kpis">
      {items.map((it) => (
        <div className="card kpi" key={it.label}>
          <div className="label">{it.label}</div>
          <div className="value">{it.value}</div>
          {it.hint && <div className="hint">{it.hint}</div>}
        </div>
      ))}
    </div>
  )
}
