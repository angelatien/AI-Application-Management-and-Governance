// API 客戶端:與後端溝通。所有 /api/admin/* 路徑自動帶 X-Admin-Key;
// 401 時清掉 key 並丟出 AuthError,讓上層轉回 KeyGate。

const KEY_STORAGE = 'adminKey'

export class AuthError extends Error {
  constructor(message = 'Admin key 無效或已過期') {
    super(message)
    this.name = 'AuthError'
  }
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export function setKey(k) {
  localStorage.setItem(KEY_STORAGE, k)
}

export function getKey() {
  return localStorage.getItem(KEY_STORAGE) || ''
}

export function clearKey() {
  localStorage.removeItem(KEY_STORAGE)
}

async function req(path, opts = {}) {
  const headers = { ...(opts.headers || {}) }
  const isAdmin = path.startsWith('/api/admin')
  if (isAdmin) {
    const key = getKey()
    if (key) headers['X-Admin-Key'] = key
  }
  if (opts.body !== undefined && !(opts.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
  }

  const res = await fetch(path, { ...opts, headers })

  if (res.status === 401) {
    clearKey()
    throw new AuthError()
  }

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

export function listSops() {
  return req('/api/admin/sops')
}

export function getSop(id) {
  return req(`/api/admin/sops/${encodeURIComponent(id)}`)
}

export function putSop(id, body) {
  return req(`/api/admin/sops/${encodeURIComponent(id)}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })
}

export function deleteSop(id) {
  return req(`/api/admin/sops/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

// refresh=true 會略過後端 60 秒快取,重新向 Foundry 查詢(剛部署新模型時用)。
export function listModels(refresh = false) {
  return req(`/api/admin/models${refresh ? '?refresh=true' : ''}`)
}

export function listTools() {
  return req('/api/tools')
}

export function createRun(sopId, user = 'admin') {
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
