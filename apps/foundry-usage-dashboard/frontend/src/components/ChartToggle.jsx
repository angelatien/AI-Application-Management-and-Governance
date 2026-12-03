// 卡片標題列右側的圖型切換器。options: [{ value, label }]
export default function ChartToggle({ options, value, onChange }) {
  return (
    <div className="toggle chart-toggle" role="group">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          className={value === o.value ? 'active' : ''}
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}
