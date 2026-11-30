import { useCallback, useEffect, useState } from 'react'
import { api } from './api.js'
import { timeLabel } from './format.js'
import Dashboard from './Dashboard.jsx'
import Spendings from './Spendings.jsx'
import Settings from './Settings.jsx'

const ICONS = {
  Dashboard: 'M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z',
  Spendings: 'M4 6h16M4 12h16M4 18h10',
  Settings: 'M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zm7.4-2.5a7.6 7.6 0 0 0 0-2l2-1.6-2-3.4-2.4 1a7.4 7.4 0 0 0-1.7-1L15 3.5h-4l-.3 2.5a7.4 7.4 0 0 0-1.7 1l-2.4-1-2 3.4 2 1.6a7.6 7.6 0 0 0 0 2l-2 1.6 2 3.4 2.4-1a7.4 7.4 0 0 0 1.7 1l.3 2.5h4l.3-2.5a7.4 7.4 0 0 0 1.7-1l2.4 1 2-3.4-2-1.6z',
}
const TABS = ['Dashboard', 'Spendings', 'Settings']

function Icon({ name }) {
  const filled = name === 'Dashboard'
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"
      fill={filled ? 'currentColor' : 'none'} stroke={filled ? 'none' : 'currentColor'}
      strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={ICONS[name]} />
    </svg>
  )
}

export default function App() {
  const [tab, setTab] = useState('Dashboard')
  const [status, setStatus] = useState(null)
  const [notice, setNotice] = useState(null)
  const [dataVersion, setDataVersion] = useState(0)   // bump to make pages reload their data
  const [listFilters, setListFilters] = useState({})
  const [syncing, setSyncing] = useState(false)

  const refreshStatus = useCallback(() => {
    api.status().then(setStatus).catch((err) => setNotice({ type: 'error', text: err.message }))
  }, [])

  useEffect(() => {
    // Google sign-in redirects back here with ?connected=1 or ?error=...
    const params = new URLSearchParams(window.location.search)
    if (params.get('connected')) {
      setNotice({ type: 'ok', text: 'Gmail connected. Pick a date range and scan your emails.' })
      setTab('Settings')
    } else if (params.get('error')) {
      setNotice({ type: 'error', text: params.get('error') })
      setTab('Settings')
    }
    if (params.size) window.history.replaceState(null, '', window.location.pathname)
    refreshStatus()
    const timer = setInterval(refreshStatus, 60_000)
    return () => clearInterval(timer)
  }, [refreshStatus])

  const dataChanged = () => {
    setDataVersion((v) => v + 1)
    refreshStatus()
  }

  const syncLatest = async () => {
    setSyncing(true)
    try {
      const stats = await api.syncLatest()
      setNotice({ type: 'ok', text: `Checked ${stats.emails_checked} new emails · ${stats.added} spendings added.` })
      dataChanged()
    } catch (err) {
      setNotice({ type: 'error', text: err.message })
    } finally {
      setSyncing(false)
    }
  }

  const openList = (filters) => {
    setListFilters(filters)
    setTab('Spendings')
  }

  const gmail = status?.gmail
  const busy = syncing || status?.syncing
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">₹</span>
          <span className="brand-name">SpendLens</span>
        </div>
        <nav className="nav" aria-label="Pages">
          {TABS.map((name) => (
            <button key={name} className={tab === name ? 'nav-item active' : 'nav-item'}
              onClick={() => { if (name === 'Spendings') setListFilters({}); setTab(name) }}
              aria-current={tab === name ? 'page' : undefined}>
              <Icon name={name} />
              <span>{name}</span>
            </button>
          ))}
        </nav>
        <div className="sidebar-foot">
          {gmail?.connected ? (
            <>
              <div className="account">
                <span className="dot ok" aria-hidden="true" />
                <span className="account-email" title={gmail.email}>{gmail.email}</span>
              </div>
              <div className="sync-meta">Synced {timeLabel(status.last_polled_at || status.last_sync?.finished_at)}</div>
              <button className="btn block" onClick={syncLatest} disabled={busy}>
                {busy ? 'Syncing…' : 'Sync now'}
              </button>
            </>
          ) : status && (
            <button className="btn primary block" onClick={() => setTab('Settings')}>Connect Gmail</button>
          )}
        </div>
      </aside>

      <main className="main">
        {notice && (
          <div className={`toast ${notice.type}`} role={notice.type === 'error' ? 'alert' : 'status'}>
            <span>{notice.text}</span>
            <button className="toast-close" onClick={() => setNotice(null)} aria-label="Dismiss">✕</button>
          </div>
        )}
        {tab === 'Dashboard' && (
          <Dashboard status={status} version={dataVersion} onOpenList={openList} onNotice={setNotice}
            onStatusChange={refreshStatus} goToSettings={() => setTab('Settings')} />
        )}
        {tab === 'Spendings' && <Spendings version={dataVersion} initialFilters={listFilters} />}
        {tab === 'Settings' && (
          <Settings status={status} onNotice={setNotice} onDataChanged={dataChanged} />
        )}
      </main>
    </div>
  )
}
