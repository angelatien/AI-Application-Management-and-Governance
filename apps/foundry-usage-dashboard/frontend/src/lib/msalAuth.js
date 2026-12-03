// Acquires Entra ID access tokens for the KnowledgeBase API, so calls from
// knowledgeApi.js can carry a Bearer token once the API is protected by
// Container Apps Easy Auth (configured with --action Return401, so anonymous
// calls get 401 instead of a redirect).
//
// Entirely opt-in via env vars: if VITE_MSAL_CLIENT_ID / VITE_MSAL_TENANT_ID
// / VITE_KNOWLEDGE_BASE_API_SCOPE aren't set, msalEnabled() is false and
// knowledgeApi.js falls back to its previous no-auth behavior untouched.
// Setting these up requires Entra ID app registrations this code does not
// create — see apps/knowledge-base/README.md.
import { InteractionRequiredAuthError, PublicClientApplication } from '@azure/msal-browser'

const clientId = import.meta.env.VITE_MSAL_CLIENT_ID || ''
const tenantId = import.meta.env.VITE_MSAL_TENANT_ID || ''
const apiScope = import.meta.env.VITE_KNOWLEDGE_BASE_API_SCOPE || ''

export function msalEnabled() {
  return Boolean(clientId && tenantId && apiScope)
}

let msalInstance = null
let initPromise = null

function getInstance() {
  if (!msalInstance) {
    msalInstance = new PublicClientApplication({
      auth: {
        clientId,
        authority: `https://login.microsoftonline.com/${tenantId}`,
        redirectUri: window.location.origin,
      },
      cache: { cacheLocation: 'sessionStorage' },
    })
  }
  return msalInstance
}

function ensureInitialized() {
  if (!initPromise) {
    const instance = getInstance()
    initPromise = instance.initialize().then(() => instance.handleRedirectPromise())
  }
  return initPromise
}

async function acquireToken() {
  await ensureInitialized()
  const instance = getInstance()
  const request = { scopes: [apiScope] }

  let account = instance.getActiveAccount() || instance.getAllAccounts()[0]
  if (!account) {
    // First knowledge-base lookup in this session: prompts an interactive
    // sign-in popup. Expected to happen the first time a user expands a
    // conversation row, not on page load — see ConversationsSection.jsx.
    try {
      const result = await instance.loginPopup(request)
      account = result.account
      instance.setActiveAccount(account)
      return result.accessToken
    } catch (err) {
      console.warn('[knowledgeApi] Entra ID sign-in failed or was cancelled; source badges will be hidden.', err)
      return null
    }
  }

  try {
    const result = await instance.acquireTokenSilent({ ...request, account })
    return result.accessToken
  } catch (err) {
    if (err instanceof InteractionRequiredAuthError) {
      try {
        const result = await instance.acquireTokenPopup(request)
        return result.accessToken
      } catch (popupErr) {
        console.warn('[knowledgeApi] Interactive token acquisition failed.', popupErr)
        return null
      }
    }
    console.warn('[knowledgeApi] Silent token acquisition failed.', err)
    return null
  }
}

// De-dupes concurrent callers (e.g. several conversation rows expanded in
// quick succession) onto a single in-flight request, so we never fire two
// login popups at once — MSAL throws if you try.
let pendingRequest = null

export function getKnowledgeBaseToken() {
  if (!msalEnabled()) return Promise.resolve(null)
  if (!pendingRequest) {
    pendingRequest = acquireToken().finally(() => {
      pendingRequest = null
    })
  }
  return pendingRequest
}
