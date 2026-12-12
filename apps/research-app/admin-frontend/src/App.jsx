import { useEffect, useState } from 'react'
import { getKey, setKey, clearKey } from './api'
import SopList from './pages/SopList'
import Editor from './pages/Editor'

function useHashRoute() {
  const [hash, setHash] = useState(() => window.location.hash || '#/')
  useEffect(() => {
    const onChange = () => setHash(window.location.hash || '#/')
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return hash
}

function KeyGate({ onKeySet }) {
  const [value, setValue] = useState('')

  function handleSubmit(e) {
    e.preventDefault()
    if (!value.trim()) return
    setKey(value.trim())
    onKeySet()
  }

  return (
    <div className="key-gate">
      <form className="key-gate-card" onSubmit={handleSubmit}>
        <h1>輸入 Admin API Key</h1>
        <p className="muted">本機開發若後端未設定 ADMIN_API_KEY,輸入任意值即可。</p>
        <input
          type="password"
          autoFocus
          placeholder="Admin API Key"
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <button type="submit">儲存並繼續</button>
      </form>
    </div>
  )
}

export default function App() {
  const [hasKey, setHasKey] = useState(() => !!getKey())
  const hash = useHashRoute()

  function handleAuthError() {
    clearKey()
    setHasKey(false)
  }

  if (!hasKey) {
    return <KeyGate onKeySet={() => setHasKey(true)} />
  }

  let page
  if (hash === '#/new') {
    page = <Editor key={hash} isNew onAuthError={handleAuthError} />
  } else if (hash.startsWith('#/edit/')) {
    const sopId = decodeURIComponent(hash.slice('#/edit/'.length))
    page = <Editor key={hash} sopId={sopId} onAuthError={handleAuthError} />
  } else {
    page = <SopList onAuthError={handleAuthError} />
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <span className="app-title">SOP 管理後台</span>
      </header>
      <main className="app-main">{page}</main>
    </div>
  )
}
