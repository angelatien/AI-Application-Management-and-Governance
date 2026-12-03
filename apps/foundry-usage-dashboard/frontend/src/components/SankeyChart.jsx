import { useMemo, useRef, useState, useEffect } from 'react'
import { sankey, sankeyLinkHorizontal, sankeyLeft } from 'd3-sankey'
import { CAT, STATUS, INK, fmt } from '../lib/theme.js'
import { useI18n } from '../lib/i18n.jsx'

// Layer 0 = user, 1 = agent, 2 = tool, 3 = outcome.
// Node color: layers 0-2 use the categorical palette keyed by layer (identity
// within a layer is carried by the label + position); outcome uses status.
function nodeColor(node) {
  if (node.layer === 3) {
    if (node.name === 'Success') return STATUS.good
    if (node.name === 'Failed') return STATUS.critical
    return STATUS.warning
  }
  return CAT[node.layer % CAT.length]
}

export default function SankeyChart({ data, height = 420 }) {
  const { t } = useI18n()
  const wrapRef = useRef(null)
  const [width, setWidth] = useState(900)
  const [hover, setHover] = useState(null)

  useEffect(() => {
    const el = wrapRef.current
    if (!el) return
    const ro = new ResizeObserver((entries) => {
      setWidth(Math.max(560, entries[0].contentRect.width))
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const layout = useMemo(() => {
    if (!data?.nodes?.length || !data?.links?.length) return null
    const gen = sankey()
      .nodeAlign(sankeyLeft)
      .nodeWidth(14)
      .nodePadding(14)
      .extent([[0, 8], [width - 0, height - 8]])
    return gen({
      nodes: data.nodes.map((n) => ({ ...n })),
      links: data.links.map((l) => ({ ...l })),
    })
  }, [data, width, height])

  if (!layout) return <div className="muted">–</div>

  const linkPath = sankeyLinkHorizontal()
  const label = (name) =>
    name === 'Success' ? t('success')
      : name === 'Failed' ? t('failed')
      : name === 'Other users' ? t('other')
      : name === 'Direct answer' ? t('directAnswer')
      : name

  return (
    <div ref={wrapRef} style={{ position: 'relative' }}>
      <svg width={width} height={height} role="img" aria-label="workflow sankey">
        {layout.links.map((l, i) => {
          const active = hover != null &&
            (hover.type === 'link' ? hover.i === i
              : l.source.index === hover.i || l.target.index === hover.i)
          return (
            <path
              key={i}
              d={linkPath(l)}
              fill="none"
              stroke={nodeColor(l.source)}
              strokeOpacity={hover == null ? 0.28 : active ? 0.55 : 0.08}
              strokeWidth={Math.max(1.5, l.width)}
              onMouseEnter={() => setHover({ type: 'link', i, link: l })}
              onMouseLeave={() => setHover(null)}
            />
          )
        })}
        {layout.nodes.map((n) => (
          <g key={n.index}
            onMouseEnter={() => setHover({ type: 'node', i: n.index, node: n })}
            onMouseLeave={() => setHover(null)}>
            <rect x={n.x0} y={n.y0} width={n.x1 - n.x0} height={Math.max(2, n.y1 - n.y0)}
              rx={3} fill={nodeColor(n)} stroke="#fff" strokeWidth={1} />
            <text
              x={n.layer === 3 ? n.x0 - 6 : n.x1 + 6}
              y={(n.y0 + n.y1) / 2}
              dy="0.35em"
              textAnchor={n.layer === 3 ? 'end' : 'start'}
              style={{ fontSize: 11.5, fill: INK.primary, pointerEvents: 'none' }}>
              {label(n.name)}
              <tspan style={{ fill: INK.muted }}> {fmt.compact(n.value)}</tspan>
            </text>
          </g>
        ))}
      </svg>
      {hover?.type === 'link' && (
        <div style={{
          position: 'absolute', left: 12, top: 4, background: '#fff',
          border: `1px solid ${INK.border}`, borderRadius: 8, padding: '6px 10px',
          fontSize: 12, boxShadow: '0 2px 8px rgba(0,0,0,0.08)', pointerEvents: 'none',
        }}>
          {label(hover.link.source.name)} → {label(hover.link.target.name)} ·{' '}
          <b>{fmt.int(hover.link.value)}</b>
        </div>
      )}
    </div>
  )
}
