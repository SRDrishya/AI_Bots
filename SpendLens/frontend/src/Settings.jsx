import { useEffect, useState } from 'react'
import { api } from './api.js'
import { isoDate, timeLabel } from './format.js'

function GmailCard({ status, onNotice, onDataChanged }) {
  const gmail = status?.gmail
  const disconnect = async () => {
    if (!window.confirm('Disconnect Gmail? Your saved spendings stay; automatic syncing stops.')) return
    try {
      await api.disconnect()
      onDataChanged()
    } catch (err) {
      onNotice({ type: 'error', text: err.message })
    }
  }
  return (
    <section className="card">
      <h2>Gmail account</h2>
      {!gmail ? <p className="muted">Loading…</p> : !gmail.configured ? (
        <p className="error-text">
          Google sign-in isn’t set up yet. Add <code>GOOGLE_OAUTH_CLIENT_ID</code> and{' '}
          <code>GOOGLE_OAUTH_CLIENT_SECRET</code> to <code>backend/.env</code> (see README), then restart the backend.
        </p>
      ) : gmail.connected ? (
        <div className="row">
          <span className="status-dot ok" aria-hidden="true" />
          <span>Connected as <strong>{gmail.email}</strong></span>
          <div className="spacer" />
          <button className="btn ghost" onClick={disconnect}>Disconnect</button>
        </div>
      ) : (
        <div className="row">
          <span className="muted">SpendLens asks Google for read access and permission to send you the monthly report.</span>
          <div className="spacer" />
          <a className="btn primary" href={api.connectUrl}>Connect Gmail</a>
        </div>
      )}
    </section>
  )
}

function ScanCard({ status, onNotice, onDataChanged }) {
  const today = new Date()
  const [start, setStart] = useState(isoDate(new Date(today.getFullYear(), today.getMonth() - 2, 1)))
  const [end, setEnd] = useState(isoDate(today))
  const [running, setRunning] = useState(false)
  const [stats, setStats] = useState(null)
  const [rescan, setRescan] = useState(false)

  const scan = async () => {
    if (rescan && !window.confirm(
      `Re-read every email from ${start} to ${end}? Spendings in these dates are rebuilt from scratch.`)) return
    setRunning(true)
    setStats(null)
    try {
      const result = await api.syncRange(start, end, rescan)
      setStats(result)
      onDataChanged()
    } catch (err) {
      onNotice({ type: 'error', text: err.message })
    } finally {
      setRunning(false)
    }
  }

  const connected = status?.gmail?.connected
  return (
    <section className="card">
      <h2>Scan emails</h2>
      <p className="muted">Read spending emails received between two dates. Emails already read are skipped, so re-scanning is safe.</p>
      <div className="row wrap">
        <label className="field inline"><span>From</span>
          <input type="date" value={start} max={end} onChange={(e) => setStart(e.target.value)} /></label>
        <label className="field inline"><span>To</span>
          <input type="date" value={end} min={start} max={isoDate(today)} onChange={(e) => setEnd(e.target.value)} /></label>
        <button className="btn primary" onClick={scan} disabled={!connected || running || status?.syncing}>
          {running ? 'Scanning… this can take a few minutes' : 'Scan'}
        </button>
      </div>
      <label className="check">
        <input type="checkbox" checked={rescan} onChange={(e) => setRescan(e.target.checked)} />
        <span>Re-read emails already scanned <span className="muted">(rebuilds spendings in these dates; use after SpendLens gets better at reading your bank’s emails)</span></span>
      </label>
      {stats && (
        <ul className="stats">
          <li><strong>{stats.emails_checked}</strong> emails checked</li>
          <li><strong>{stats.added}</strong> spendings added</li>
          <li><strong>{stats.merged}</strong> duplicates merged</li>
          <li><strong>{stats.ignored}</strong> not spending</li>
          <li><strong>{stats.read_by_ai}</strong> read by AI</li>
          {stats.unreadable > 0 && (
            <li className="warn-text">
              <strong>{stats.unreadable}</strong> couldn’t be read{status?.ai_enabled ? ' (will retry on next scan)' : ' (add an OpenAI key to read these)'}
            </li>
          )}
        </ul>
      )}
    </section>
  )
}

function AutomationCard({ status }) {
  if (!status) return null
  const scheduler = status.scheduler
  return (
    <section className="card">
      <h2>Automatic syncing &amp; reports</h2>
      <dl className="facts">
        <dt>New emails</dt>
        <dd>Checked every {scheduler.poll_minutes} minutes while the backend is running. Last check: {timeLabel(status.last_polled_at)}.</dd>
        <dt>Month-end email</dt>
        <dd>Category totals are emailed to you on the last day of each month after {scheduler.month_end_hour}:00 IST, if the backend is running then. Missed one? Pick the month on the Dashboard and click <em>Email this month’s report</em>.</dd>
        <dt>AI reading</dt>
        <dd>{status.ai_enabled
          ? 'On: emails the rules can’t read are sent to OpenAI (trimmed text with account numbers masked).'
          : 'Off: add OPENAI_API_KEY to backend/.env to read unusual email formats.'}</dd>
      </dl>
      {scheduler.last_error && <p className="error-text">Last problem: {scheduler.last_error}</p>}
    </section>
  )
}

function CategoriesCard({ onNotice, onDataChanged }) {
  const [rows, setRows] = useState(null)
  const [saving, setSaving] = useState(false)
  const [dirty, setDirty] = useState(false)

  const load = () => api.categories().then(({ categories }) => {
    setRows(categories.map((c) => ({ original: c.name, name: c.name, keywords: c.keywords.join(', ') })))
    setDirty(false)
  }).catch((err) => onNotice({ type: 'error', text: err.message }))

  useEffect(() => { load() }, [])   // eslint-disable-line react-hooks/exhaustive-deps

  const update = (index, key, value) => {
    setRows((current) => current.map((row, i) => (i === index ? { ...row, [key]: value } : row)))
    setDirty(true)
  }
  const remove = (index) => {
    setRows((current) => current.filter((_, i) => i !== index))
    setDirty(true)
  }
  const add = () => {
    setRows((current) => [...current.filter((r) => r.original !== 'Other'), { original: null, name: '', keywords: '' },
      ...current.filter((r) => r.original === 'Other')])
    setDirty(true)
  }

  const save = async () => {
    setSaving(true)
    const renames = Object.fromEntries(rows.filter((r) => r.original && r.original !== r.name.trim())
      .map((r) => [r.original, r.name.trim()]))
    const categories = rows.map((r) => ({
      name: r.name.trim(),
      keywords: r.keywords.split(',').map((k) => k.trim()).filter(Boolean),
    }))
    try {
      await api.saveCategories(categories, renames)
      onNotice({ type: 'ok', text: 'Categories saved. New emails will use the updated keywords.' })
      await load()
      onDataChanged()
    } catch (err) {
      onNotice({ type: 'error', text: err.message })
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="card">
      <div className="list-head">
        <h2>Categories</h2>
        <div className="row">
          <button className="btn ghost" onClick={add} disabled={!rows}>Add category</button>
          <button className="btn primary" onClick={save} disabled={!dirty || saving}>{saving ? 'Saving…' : 'Save'}</button>
        </div>
      </div>
      <p className="muted small">
        A spending gets the first category whose keyword appears in its merchant name (then in the email text).
        Renaming moves existing spendings; deleting a category moves them to Other.
      </p>
      {rows && (
        <div className="cat-list">
          {rows.map((row, index) => (
            <div className="cat-row" key={row.original ?? `new-${index}`}>
              <input className="cat-name" value={row.name} aria-label="Category name" placeholder="Name"
                disabled={row.original === 'Other'} onChange={(e) => update(index, 'name', e.target.value)} />
              <input className="cat-keywords" value={row.keywords} aria-label={`Keywords for ${row.name}`}
                placeholder={row.original === 'Other' ? 'Anything that matches no other category' : 'comma, separated, keywords'}
                disabled={row.original === 'Other'} onChange={(e) => update(index, 'keywords', e.target.value)} />
              {row.original !== 'Other'
                ? <button className="btn ghost icon" onClick={() => remove(index)} aria-label={`Delete ${row.name}`}>✕</button>
                : <span className="icon-spacer" />}
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

export default function Settings({ status, onNotice, onDataChanged }) {
  return (
    <div className="page narrow-page">
      <header className="page-head">
        <div>
          <div className="eyebrow">Preferences</div>
          <h1>Settings</h1>
          <div className="page-sub">Your Gmail connection, email scanning, automation and categories.</div>
        </div>
      </header>
      <GmailCard status={status} onNotice={onNotice} onDataChanged={onDataChanged} />
      <ScanCard status={status} onNotice={onNotice} onDataChanged={onDataChanged} />
      <AutomationCard status={status} />
      <CategoriesCard onNotice={onNotice} onDataChanged={onDataChanged} />
    </div>
  )
}
