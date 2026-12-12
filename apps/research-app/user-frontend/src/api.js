// API 客戶端:與既有後端溝通,只用公開路徑(無 admin key)。
// displayName 存 localStorage,每次執行帶入 POST /api/runs 的 user 欄位做歸因。
// myRuns 是「我的紀錄」的本機索引(id/sopName/at),上限 50 筆,舊的先淘汰。

const NAME_KEY = 'displayName'
const MY_RUNS_KEY = 'myRuns'
const MY_RUNS_LIMIT = 50

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function req(path, opts = {}) {
  const headers = { ...(opts.headers || {}) }
  if (opts.body !== undefined && !(opts.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
  }

  const res = await fetch(path, { ...opts, headers })

  if (!res.ok) {
    let detail = res.statusText
    try {
      const data = await res.json()
      detail = data.detail || detail
    } catch {
      // 非 JSON 錯誤內容,維持 statusText
    }
    throw new ApiError(detail, res.status)
  }

  if (res.status === 204) return null
  const text = await res.text()
  return text ? JSON.parse(text) : null
}

export async function listSops() {
  const sops = await req('/api/sops')
  return sops.filter((s) => s.enabled)
}

export function createRun(sopId, user) {
  return req('/api/runs', {
    method: 'POST',
    body: JSON.stringify({ sop_id: sopId, user }),
  })
}

export function getRun(id) {
  return req(`/api/runs/${encodeURIComponent(id)}`)
}

export function eventsUrl(id) {
  return `/api/runs/${encodeURIComponent(id)}/events`
}

export function artifactUrl(id, filename) {
  return `/api/runs/${encodeURIComponent(id)}/artifacts/${encodeURIComponent(filename)}`
}

// --- 使用者名稱 ---

export function getName() {
  return localStorage.getItem(NAME_KEY) || ''
}

export function setName(name) {
  localStorage.setItem(NAME_KEY, name)
}

// --- 我的紀錄(localStorage,上限 50 筆,最新在前)---

export function getMyRuns() {
  try {
    const raw = localStorage.getItem(MY_RUNS_KEY)
    const list = raw ? JSON.parse(raw) : []
    return Array.isArray(list) ? list : []
  } catch {
    return []
  }
}

export function addMyRun(entry) {
  const list = getMyRuns()
  list.unshift(entry)
  const trimmed = list.slice(0, MY_RUNS_LIMIT)
  localStorage.setItem(MY_RUNS_KEY, JSON.stringify(trimmed))
  return trimmed
}
