// Validated categorical palette (dataviz six-checks: PASS in light & dark).
// Fixed assignment order — never cycled, never reassigned on filter.
export const CAT = ['#2373D9', '#E8661D', '#0E9888', '#9D63E8', '#C7357F', '#7A8F1C']

// Status palette — reserved for state, never used as "series N".
export const STATUS = {
  good: '#1D8649',
  warning: '#B96A0B',
  critical: '#C43E3E',
}

export const INK = {
  primary: '#1b1a19',
  secondary: '#5f5e5c',
  muted: '#8a8886',
  grid: '#e8e6e3',
  surface: '#fcfcfb',
  card: '#ffffff',
  border: '#e1dfdd',
}

export const fmt = {
  int: (v) => (v ?? 0).toLocaleString('en-US'),
  compact: (v) => {
    if (v == null) return '0'
    if (Math.abs(v) >= 1e9) return (v / 1e9).toFixed(1) + 'B'
    if (Math.abs(v) >= 1e6) return (v / 1e6).toFixed(1) + 'M'
    if (Math.abs(v) >= 1e3) return (v / 1e3).toFixed(1) + 'K'
    return String(Math.round(v))
  },
  usd: (v) => '$' + (v ?? 0).toLocaleString('en-US', { maximumFractionDigits: 2 }),
  ms: (v) => {
    if (v == null) return '–'
    if (v >= 1000) return (v / 1000).toFixed(2) + 's'
    return Math.round(v) + 'ms'
  },
  dur: (v) => {
    if (v == null) return '–'
    if (v >= 60000) {
      let m = Math.floor(v / 60000)
      let s = Math.round((v % 60000) / 1000)
      if (s === 60) { m += 1; s = 0 }
      return m + 'm ' + s + 's'
    }
    if (v >= 1000) return (v / 1000).toFixed(1) + 's'
    return Math.round(v) + 'ms'
  },
  pct: (v) => (v ?? 0).toFixed(1) + '%',
  date: (v) => (v ? String(v).slice(5, 10) : ''),
}
