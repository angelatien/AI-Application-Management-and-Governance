import { useEffect, useState } from 'react'
import * as api from '../api'

// 只顯示 enabled 的工具(api.listSops 已過濾);點卡片進入執行頁。
export default function ToolList() {
  const [sops, setSops] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    api
      .listSops()
      .then((data) => {
        if (!cancelled) setSops(data)
      })
      .catch((e) => {
        if (!cancelled) setError(e.message || '載入工具清單失敗')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <div className="tool-list">
      <h1 className="page-title">選擇一個工具</h1>
      <p className="muted">選擇下方工具,填寫名稱後即可開始執行。</p>

      {error && <div className="error-banner">{error}</div>}

      {loading ? (
        <div className="muted center-pad">載入中…</div>
      ) : sops.length === 0 ? (
        <div className="muted center-pad">目前沒有開放的工具,請稍後再回來查看。</div>
      ) : (
        <div className="tool-cards">
          {sops.map((sop) => (
            <a key={sop.id} className="tool-card" href={`#/run/${encodeURIComponent(sop.id)}`}>
              <div className="tool-card-name">{sop.name}</div>
              <div className="tool-card-meta">
                <span>{sop.steps?.length ?? 0} 個步驟</span>
                <span>·</span>
                <span>預算 {sop.budget.toLocaleString()} tokens</span>
              </div>
            </a>
          ))}
        </div>
      )}
    </div>
  )
}
