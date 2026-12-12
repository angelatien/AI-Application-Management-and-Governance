import { useEffect, useRef, useState } from 'react'
import * as api from '../api'
import { STATUS_LABEL } from '../labels'

// props:{sopId}。流程:填名稱(必填,預填 getName)→ 開始執行 → setName + createRun +
// myRuns.push → 用 EventSource 訂閱 SSE 逐步更新(步驟名/狀態/tokens/預算條)。
// SSE 連線出錯(代理逾時、網路抖動等)時退回每 3 秒輪詢 getRun,直到終態。
// 429/403 依 Global Constraints 顯示友善訊息;其餘錯誤顯示後端 detail。
// 執行中若使用者重新整理頁面,這裡的即時狀態會消失,但 myRuns 已記錄該筆,
// 可從「我的紀錄」(#/history)點開重新查詢狀態——不在這裡另外做復原。
const TERMINAL = new Set(['succeeded', 'failed', 'budget_exceeded', 'interrupted'])

const STEP_STATUS_LABEL = {
  ok: '完成',
  soft_exceeded: '完成(接近上限)',
  hard_exceeded: '中止(超過上限)',
  failed: '失敗',
}

export default function RunTool({ sopId }) {
  const [sops, setSops] = useState(null)
  const [name, setNameInput] = useState(() => api.getName())
  const [run, setRun] = useState(null)
  const [error, setError] = useState('')
  const [starting, setStarting] = useState(false)
  const esRef = useRef(null)
  const pollRef = useRef(null)

  useEffect(() => {
    let cancelled = false
    api.listSops().then((data) => {
      if (!cancelled) setSops(data)
    }).catch(() => {
      if (!cancelled) setSops([])
    })
    return () => {
      cancelled = true
    }
  }, [])

  function stopStreams() {
    if (esRef.current) {
      esRef.current.close()
      esRef.current = null
    }
    if (pollRef.current) {
      clearInterval(pollRef.current)
      pollRef.current = null
    }
  }

  // 切換工具或離開頁面時關掉連線與輪詢計時器,避免對已消失的元件呼叫 setState。
  useEffect(() => stopStreams, [])

  function startPolling(runId) {
    stopStreams()
    pollRef.current = setInterval(async () => {
      try {
        const r = await api.getRun(runId)
        setRun(r)
        if (TERMINAL.has(r.status)) stopStreams()
      } catch {
        // 輪詢單次失敗不中止,下一輪再試。
      }
    }, 3000)
  }

  function subscribe(runId) {
    stopStreams()
    const es = new EventSource(api.eventsUrl(runId))
    esRef.current = es
    es.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data)
        if (data.run) setRun(data.run)
        if (data.type === 'run_finished') stopStreams()
      } catch {
        // 理論上後端固定送 JSON,忽略無法解析的事件
      }
    }
    es.onerror = () => startPolling(runId)
  }

  async function handleStart() {
    const trimmed = name.trim()
    if (!trimmed) {
      setError('請先填寫姓名')
      return
    }
    setError('')
    setStarting(true)
    try {
      api.setName(trimmed)
      const created = await api.createRun(sopId, trimmed)
      api.addMyRun({ id: created.id, sopName: created.sop_name, at: created.created_at })
      setRun(created)
      subscribe(created.id)
    } catch (e) {
      if (e.status === 429) {
        setError(e.message || '目前使用人數較多,請稍候再試')
      } else if (e.status === 403) {
        setError('此工具目前未開放')
      } else {
        setError(e.message || '啟動執行失敗')
      }
    } finally {
      setStarting(false)
    }
  }

  const sop = sops?.find((s) => s.id === sopId)
  const notAvailable = sops !== null && !sop && !run
  const isTerminal = !!run && TERMINAL.has(run.status)
  const isBusy = starting || (!!run && !isTerminal)
  const budgetLimit = run?.budget_limit ?? sop?.budget ?? 0
  const budgetPct = budgetLimit > 0 && run ? Math.min(100, (run.tokens_used / budgetLimit) * 100) : 0

  return (
    <div className="run-tool">
      <a className="back-link" href="#/">
        ← 返回工具清單
      </a>

      <h1 className="page-title">{sop?.name || run?.sop_name || sopId}</h1>

      {notAvailable ? (
        <div className="error-banner" role="alert">此工具目前未開放,請返回工具清單選擇其他工具。</div>
      ) : (
        <div className="run-card">
          {!run && (
            <div className="run-form">
              <label className="field">
                <span>您的姓名</span>
                <input
                  type="text"
                  placeholder="請輸入姓名"
                  value={name}
                  onChange={(e) => setNameInput(e.target.value)}
                  disabled={starting}
                />
              </label>
              <button className="primary" onClick={handleStart} disabled={starting}>
                {starting ? '啟動中…' : '開始執行'}
              </button>
            </div>
          )}

          {error && <div className="error-banner" role="alert">{error}</div>}

          {run && (
            <>
              <p className="run-status-line">
                狀態:<strong>{STATUS_LABEL[run.status] || run.status}</strong>
                {' · '}累積 tokens:{run.tokens_used}
                {budgetLimit > 0 && <> / {budgetLimit}</>}
              </p>

              {budgetLimit > 0 && (
                <div className="budget-bar">
                  <div
                    className={
                      budgetPct >= 100 ? 'budget-bar-fill over' : 'budget-bar-fill'
                    }
                    style={{ width: `${budgetPct}%` }}
                  />
                </div>
              )}

              {run.steps.length > 0 && (
                <ul className="step-progress">
                  {run.steps.map((s) => (
                    <li key={s.id} className={`step-progress-item status-${s.status}`}>
                      <span className="step-progress-name">{s.name}</span>
                      <span className="step-progress-status">
                        {STEP_STATUS_LABEL[s.status] || s.status}
                        {s.tokens != null && ` · ${s.tokens} tokens`}
                      </span>
                    </li>
                  ))}
                </ul>
              )}

              {isBusy && !isTerminal && <div className="muted">執行中,請稍候…</div>}

              {isTerminal && (
                <div className="run-summary">
                  {run.status === 'succeeded' ? (
                    <div className="run-summary-ok">執行完成!</div>
                  ) : (
                    <div className="error-banner" role="alert">
                      {run.error || STATUS_LABEL[run.status] || '執行未成功'}
                    </div>
                  )}

                  {run.artifacts.length > 0 && (
                    <div className="run-artifacts">
                      <span className="muted">產出檔案:</span>
                      <div className="chip-row">
                        {run.artifacts.map((f) => (
                          <a
                            key={f}
                            href={api.artifactUrl(run.id, f)}
                            target="_blank"
                            rel="noreferrer"
                            className="chip"
                          >
                            下載 {f}
                          </a>
                        ))}
                      </div>
                    </div>
                  )}

                  <a className="secondary-link" href="#/history">
                    查看我的紀錄
                  </a>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}
