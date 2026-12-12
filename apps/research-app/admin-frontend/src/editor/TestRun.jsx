import { Fragment, useEffect, useRef, useState } from 'react'
import * as api from '../api'

// props:{sopId}。按「執行測試」→ createRun → 用 EventSource 訂閱 SSE 逐步更新;
// SSE 連線出錯(代理逾時、網路抖動等)時退回每 3 秒輪詢 getRun,直到終態。
// 429(排隊已滿)/403(SOP 未啟用)顯示對應訊息,其餘錯誤顯示後端 detail。
const TERMINAL = new Set(['succeeded', 'failed', 'budget_exceeded', 'interrupted'])

const STATUS_LABEL = {
  queued: '排隊中',
  running: '執行中',
  succeeded: '成功',
  failed: '失敗',
  budget_exceeded: '超出預算',
  interrupted: '已中斷',
}

const STEP_STATUS_LABEL = {
  ok: 'OK',
  soft_exceeded: '軟上限告警',
  hard_exceeded: '硬上限中止',
  failed: '失敗',
}

export default function TestRun({ sopId, dirty }) {
  const [run, setRun] = useState(null)
  const [error, setError] = useState('')
  const [starting, setStarting] = useState(false)
  const esRef = useRef(null)
  const pollRef = useRef(null)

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

  // 元件卸載(切換到別的 SOP、返回清單)時關掉連線與輪詢計時器,避免對已消失的
  // 元件呼叫 setState 或留下背景 fetch。
  useEffect(() => stopStreams, [])

  function startPolling(runId) {
    stopStreams()
    pollRef.current = setInterval(async () => {
      try {
        const r = await api.getRun(runId)
        setRun(r)
        if (TERMINAL.has(r.status)) stopStreams()
      } catch {
        // 輪詢單次失敗不中止,下一輪再試;使用者也可以隨時重新按執行。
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

  async function handleRunClick() {
    setError('')
    setStarting(true)
    try {
      const created = await api.createRun(sopId)
      setRun(created)
      subscribe(created.id)
    } catch (e) {
      if (e instanceof api.AuthError) {
        setError('Admin key 無效或已過期,請重新整理頁面')
      } else if (e.status === 429) {
        setError('排隊已滿,請稍後再試')
      } else if (e.status === 403) {
        setError('此 SOP 未啟用,無法執行')
      } else {
        setError(e.message || '啟動執行失敗')
      }
    } finally {
      setStarting(false)
    }
  }

  const isTerminal = !!run && TERMINAL.has(run.status)
  const isBusy = starting || (!!run && !isTerminal)

  return (
    <div className="test-run">
      <div className="test-run-header">
        <h3>試跑</h3>
        <button onClick={handleRunClick} disabled={isBusy}>
          {starting ? '啟動中…' : isBusy ? '執行中…' : '執行測試'}
        </button>
      </div>

      {dirty && (
        <p className="field-warning">
          有尚未儲存的變更:試跑執行的是「已儲存」的版本,請先按上方的「儲存」。
        </p>
      )}
      {error && <div className="error-banner">{error}</div>}

      {run && (
        <>
          <p className="muted">
            狀態:{STATUS_LABEL[run.status] || run.status}
            {' · '}累積 tokens:{run.tokens_used}
            {' · '}預估成本:${run.est_cost.toFixed(4)}
          </p>

          {run.steps.length > 0 && (
            <table className="sop-table test-run-steps">
              <thead>
                <tr>
                  <th>#</th>
                  <th>名稱</th>
                  <th>模型</th>
                  <th>狀態</th>
                  <th>Tokens</th>
                </tr>
              </thead>
              <tbody>
                {run.steps.map((s) => (
                  <Fragment key={s.id}>
                    <tr>
                      <td>{s.seq}</td>
                      <td>{s.name}</td>
                      <td className="mono">{s.model || '—'}</td>
                      <td>{STEP_STATUS_LABEL[s.status] || s.status}</td>
                      <td>
                        {s.tokens ?? '—'}
                        {s.tokens != null && <span className="muted"> / {s.hard_limit}</span>}
                      </td>
                    </tr>
                    {(s.error || s.output) && (
                      <tr className="test-run-detail-row">
                        <td />
                        <td colSpan={4}>
                          {s.error && <div className="error-banner">{s.error}</div>}
                          {s.output && (
                            <details>
                              <summary>查看這一步的輸出</summary>
                              <pre className="test-run-output">{s.output}</pre>
                            </details>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          )}

          {isTerminal && (
            <div className="test-run-summary">
              <p>
                <strong>終態:{STATUS_LABEL[run.status] || run.status}</strong>
              </p>
              {run.error && <div className="error-banner">{run.error}</div>}
              {run.artifacts.length > 0 && (
                <div className="test-run-artifacts">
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
                        {f}
                      </a>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  )
}
