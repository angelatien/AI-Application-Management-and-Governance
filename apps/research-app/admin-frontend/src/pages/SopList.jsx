import { useEffect, useState } from 'react'
import * as api from '../api'

function nextCopyId(baseId, existingIds) {
  let n = 1
  let candidate = `${baseId}-copy-${n}`
  while (existingIds.has(candidate)) {
    n += 1
    candidate = `${baseId}-copy-${n}`
  }
  return candidate
}

export default function SopList({ onAuthError }) {
  const [sops, setSops] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState(null)

  async function load() {
    setLoading(true)
    setError('')
    try {
      const data = await api.listSops()
      setSops(data)
    } catch (e) {
      if (e instanceof api.AuthError) {
        onAuthError()
        return
      }
      setError(e.message || '載入失敗')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [])

  async function withBusy(id, fn) {
    setBusyId(id)
    setError('')
    try {
      await fn()
    } catch (e) {
      if (e instanceof api.AuthError) {
        onAuthError()
        return
      }
      setError(e.message || '操作失敗')
    } finally {
      setBusyId(null)
    }
  }

  function toggleEnabled(sop) {
    return withBusy(sop.id, async () => {
      const full = await api.getSop(sop.id)
      const updated = { ...full, enabled: !full.enabled }
      await api.putSop(sop.id, updated)
      await load()
    })
  }

  function duplicate(sop) {
    return withBusy(sop.id, async () => {
      const full = await api.getSop(sop.id)
      const existingIds = new Set(sops.map((s) => s.id))
      const newId = nextCopyId(sop.id, existingIds)
      const copy = { ...full, id: newId, name: `${full.name}(複製)`, enabled: false }
      await api.putSop(newId, copy)
      await load()
    })
  }

  function remove(sop) {
    if (!window.confirm(`確定要刪除 SOP「${sop.name}」(${sop.id})?此動作無法復原。`)) return
    return withBusy(sop.id, async () => {
      await api.deleteSop(sop.id)
      await load()
    })
  }

  return (
    <div className="sop-list">
      <div className="sop-list-toolbar">
        <h2>SOP 清單</h2>
        <button onClick={() => (window.location.hash = '#/new')}>+ 新增 SOP</button>
      </div>

      {error && <div className="error-banner">{error}</div>}
      {loading ? (
        <div className="muted">載入中…</div>
      ) : sops.length === 0 ? (
        <div className="muted">目前沒有任何 SOP。</div>
      ) : (
        <table className="sop-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>名稱</th>
              <th>步驟數</th>
              <th>預算</th>
              <th>啟用</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {sops.map((sop) => (
              <tr key={sop.id}>
                <td className="mono">{sop.id}</td>
                <td>{sop.name}</td>
                <td>{sop.steps?.length ?? 0}</td>
                <td>{sop.budget}</td>
                <td>
                  <span className={sop.enabled ? 'badge badge-on' : 'badge badge-off'}>
                    {sop.enabled ? '啟用中' : '已停用'}
                  </span>
                </td>
                <td className="actions">
                  <button
                    disabled={busyId === sop.id}
                    onClick={() => (window.location.hash = `#/edit/${sop.id}`)}
                  >
                    編輯
                  </button>
                  <button disabled={busyId === sop.id} onClick={() => toggleEnabled(sop)}>
                    {sop.enabled ? '停用' : '啟用'}
                  </button>
                  <button disabled={busyId === sop.id} onClick={() => duplicate(sop)}>
                    複製
                  </button>
                  <button
                    className="danger"
                    disabled={busyId === sop.id}
                    onClick={() => remove(sop)}
                  >
                    刪除
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
