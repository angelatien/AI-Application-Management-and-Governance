import { useEffect, useState } from 'react'
import ToolList from './pages/ToolList'
import RunTool from './pages/RunTool'
import MyRuns from './pages/MyRuns'

function useHashRoute() {
  const [hash, setHash] = useState(() => window.location.hash || '#/')
  useEffect(() => {
    const onChange = () => setHash(window.location.hash || '#/')
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return hash
}

export default function App() {
  const hash = useHashRoute()

  let page
  if (hash.startsWith('#/run/')) {
    const sopId = decodeURIComponent(hash.slice('#/run/'.length))
    page = <RunTool key={hash} sopId={sopId} />
  } else if (hash === '#/history') {
    page = <MyRuns />
  } else {
    page = <ToolList />
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <a className="app-title" href="#/">
          AI 研究工具
        </a>
        <nav className="app-nav">
          <a className={hash === '#/' ? 'active' : ''} href="#/">
            工具
          </a>
          <a className={hash === '#/history' ? 'active' : ''} href="#/history">
            我的紀錄
          </a>
        </nav>
      </header>
      <main className="app-main">{page}</main>
    </div>
  )
}
