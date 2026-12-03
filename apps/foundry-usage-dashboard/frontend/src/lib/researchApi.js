// research-app 直呼客戶端(不經 dashboard backend,同 knowledgeApi 模式)。
// VITE_RESEARCH_APP_URL 是 build-time 變數;未設 → section 整個不出現。
const base = import.meta.env.VITE_RESEARCH_APP_URL || ''

async function getJson(path, opts) {
  const res = await fetch(`${base}${path}`, opts)
  if (!res.ok) {
    let detail = ''
    try { detail = (await res.json()).detail || '' } catch { /* keep empty */ }
    const err = new Error(detail || `${res.status}`)
    err.status = res.status
    throw err
  }
  return res.json()
}

export const researchApi = {
  enabled: () => Boolean(base),
  sops: () => getJson('/api/sops'),
  runs: () => getJson('/api/runs'),
  run: (id) => getJson(`/api/runs/${id}`),
  createRun: (sopId) => getJson('/api/runs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sop_id: sopId }),
  }),
  artifactUrl: (id, filename) => `${base}/api/runs/${id}/artifacts/${filename}`,
  eventsUrl: (id) => `${base}/api/runs/${id}/events`,
}
