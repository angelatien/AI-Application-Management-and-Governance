async function getJson(path) {
  const res = await fetch(path)
  if (!res.ok) {
    const body = await res.text()
    throw new Error(`${res.status}: ${body}`)
  }
  return res.json()
}

export const api = {
  meta: () => getJson('/api/meta'),
  overview: (days) => getJson(`/api/overview?days=${days}`),
  users: (days) => getJson(`/api/users?days=${days}`),
  workflows: (days) => getJson(`/api/workflows?days=${days}`),
  conversations: (days, limit = 50) =>
    getJson(`/api/conversations?days=${days}&limit=${limit}`),
  runs: (days) => getJson(`/api/runs?days=${days}`),
  runDetail: (id, days) =>
    getJson(`/api/runs/${encodeURIComponent(id)}?days=${days}`),
}
