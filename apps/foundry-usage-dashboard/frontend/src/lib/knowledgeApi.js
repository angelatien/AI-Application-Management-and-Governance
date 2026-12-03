// Talks directly to the KnowledgeBase service (see apps/knowledge-base),
// not to this dashboard's own backend. Requires KnowledgeBase's CORS_ORIGINS
// to include this dashboard's origin.
import { getKnowledgeBaseToken, msalEnabled } from './msalAuth.js'

const BASE_URL = import.meta.env.VITE_KNOWLEDGE_BASE_API_URL || ''

// One row per fetch_log entry for this run id, newest first. Empty when the
// run id has no matching activity — e.g. the conversation didn't go through
// a category wired to the knowledge base, or the correlation id doesn't
// line up yet (see kql.py's CONVERSATIONS comment on runId).
export async function getKnowledgeActivity(runId) {
  if (!BASE_URL || !runId) return []

  const headers = {}
  if (msalEnabled()) {
    const token = await getKnowledgeBaseToken()
    // No token (sign-in declined/failed) and the API requires one once
    // enable-auth.sh has been applied — nothing to show, fail soft.
    if (!token) return []
    headers.Authorization = `Bearer ${token}`
  }

  const res = await fetch(`${BASE_URL}/api/knowledge/activity?run_id=${encodeURIComponent(runId)}`, { headers })
  if (!res.ok) return []
  return res.json()
}

export function knowledgeBaseEnabled() {
  return Boolean(BASE_URL)
}
