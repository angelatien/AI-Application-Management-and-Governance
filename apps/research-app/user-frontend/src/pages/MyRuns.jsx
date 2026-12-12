import { useState } from 'react'
import * as api from '../api'
import { STATUS_LABEL } from '../labels'

function formatAt(iso) {
  try {
    return new Date(iso).toLocaleString('zh-TW')
  } catch {
    return iso
  }
}

// 每筆本機紀錄只存 {id, sopName, at};點開才用 getRun 查最新狀態(lazy),避免
// 一次展開全部造成大量請求。
export default function MyRuns() {
  const [entries] = useState(() => api.getMyRuns())
  const [details, setDetails] = useState({})
  const [openId, setOpenId] = useState(null)
  const [loadingId, setLoadingId] = useState(null)

  async function toggle(id) {
    if (openId === id) {
      setOpenId(null)
      return
    }
    setOpenId(id)
    if (!details[id]) {
      setLoadingId(id)
      try {
        const r = await api.getRun(id)
        setDetails((d) => ({ ...d, [id]: r }))
      } catch (e) {
        setDetails((d) => ({ ...d, [id]: { fetchError: e.message || '查詢失敗' } }))
      } finally {
        setLoadingId(null)
      }
    }
  }

  return (
    <div className="my-runs">
      <h1 className="page-title">我的紀錄</h1>
      <p className="muted">僅保存在此瀏覽器,最多 50 筆。點一筆展開查看最新狀態。</p>

      {entries.length === 0 ? (
        <div className="muted center-pad">還沒有執行紀錄,前往「工具」開始第一次執行吧。</div>
      ) : (
        <ul className="my-runs-list">
          {entries.map((entry) => {
            const detail = details[entry.id]
            const isOpen = openId === entry.id
            return (
              <li key={entry.id} className="my-runs-item">
                <button className="my-runs-row" onClick={() => toggle(entry.id)}>
                  <span className="my-runs-name">{entry.sopName}</span>
                  <span className="muted">{formatAt(entry.at)}</span>
                  {detail && !detail.fetchError && (
                    <span className={`badge badge-status-${detail.status}`}>
                      {STATUS_LABEL[detail.status] || detail.status}
                    </span>
                  )}
                </button>

                {isOpen && (
                  <div className="my-runs-detail">
                    {loadingId === entry.id && <div className="muted">查詢中…</div>}
                    {detail?.fetchError && <div className="error-banner">{detail.fetchError}</div>}
                    {detail && !detail.fetchError && (
                      <>
                        <p className="muted">
                          狀態:{STATUS_LABEL[detail.status] || detail.status}
                          {' · '}累積 tokens:{detail.tokens_used}
                        </p>
                        {detail.error && <div className="error-banner">{detail.error}</div>}
                        {detail.artifacts?.length > 0 && (
                          <div className="chip-row">
                            {detail.artifacts.map((f) => (
                              <a
                                key={f}
                                href={api.artifactUrl(detail.id, f)}
                                target="_blank"
                                rel="noreferrer"
                                className="chip"
                              >
                                下載 {f}
                              </a>
                            ))}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
