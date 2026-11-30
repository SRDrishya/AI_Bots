import { useEffect, useState } from 'react'
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'
import { api } from './api.js'
import { currentMonth, inr, monthLabel } from './format.js'
import { MAX_COLOURED_SLICES, sliceColours, useChartColors } from './theme.js'

const OTHERS = 'All others'
const NO_BANK = 'Not identified'

function previousMonth(month) {
  const [year, number] = month.split('-').map(Number)
  const date = new Date(year, number - 2, 1)
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`
}

const pct = (part, whole) => (whole > 0 ? Math.round((part / whole) * 100) : 0)

function ChartTooltip({ active, payload, total }) {
  if (!active || !payload?.length) return null
  const row = payload[0].payload
  return (
    <div className="chart-tooltip">
      <div className="tt-title">
        <span className="swatch" style={{ background: row.color }} aria-hidden="true" />{row.name}
      </div>
      <div className="tt-value">{inr(row.amount)}</div>
      <div className="tt-meta">
        {row.count} payment{row.count === 1 ? '' : 's'} · {pct(row.amount, total)}% of spending
      </div>
      {row.folded && <div className="tt-meta">{row.folded.join(', ')}</div>}
    </div>
  )
}

/** The biggest categories get their own colour; the rest share one neutral "All others" slice. */
function pieSlices(categories, theme) {
  const positive = categories.filter((c) => c.amount > 0)
  const own = positive.length <= MAX_COLOURED_SLICES ? positive : positive.slice(0, MAX_COLOURED_SLICES)
  const colours = sliceColours(theme, own.length)
  const slices = own.map((c, i) => ({ ...c, color: colours[i] }))
  const rest = positive.slice(own.length)
  if (rest.length === 1) {
    slices.push({ ...rest[0], color: theme.othersSlice })   // one leftover keeps its own name
  } else if (rest.length) {
    slices.push({
      name: OTHERS,
      amount: rest.reduce((sum, c) => sum + c.amount, 0),
      count: rest.reduce((sum, c) => sum + c.count, 0),
      color: theme.othersSlice,
      folded: rest.map((c) => c.name),
    })
  }
  return slices
}

function Change({ now, before, month }) {
  if (!before) return <span className="metric-sub">No data for the month before</span>
  const change = Math.round(((now - before) / before) * 100)
  if (change === 0) return <span className="metric-sub">Same as last month</span>
  return (
    <span className={`metric-sub ${change > 0 ? 'up' : 'down'}`}>
      {change > 0 ? '▲' : '▼'} {Math.abs(change)}% vs {monthLabel(previousMonth(month))}
    </span>
  )
}

function RankedList({ rows, max, total, onPick, mutedName, emptyText }) {
  if (!rows.length) return <p className="empty-text">{emptyText}</p>
  return (
    <ol className="ranked">
      {rows.map((row) => {
        const muted = row.name === mutedName
        return (
          <li key={row.name}>
            <button className="ranked-row" onClick={() => onPick(row.name)} title={`See ${row.name} spendings`}>
              <span className={muted ? 'ranked-name muted' : 'ranked-name'}>{row.name}</span>
              <span className="ranked-amount">{inr(row.amount)}</span>
              <span className="meter" aria-hidden="true">
                <span className={muted ? 'fill muted-fill' : 'fill'}
                  style={{ width: `${Math.max(2, (Math.max(0, row.amount) / max) * 100)}%` }} />
              </span>
              <span className="ranked-meta">
                {row.count} payment{row.count === 1 ? '' : 's'}
                {total > 0 && row.amount > 0 ? ` · ${pct(row.amount, total)}%` : ''}
              </span>
            </button>
          </li>
        )
      })}
    </ol>
  )
}

export default function Dashboard({ status, version, onOpenList, onNotice, onStatusChange, goToSettings }) {
  const [months, setMonths] = useState([])
  const [month, setMonth] = useState('')
  const [summary, setSummary] = useState(null)
  const [previous, setPrevious] = useState(null)
  const [loading, setLoading] = useState(true)
  const [sending, setSending] = useState(false)
  const theme = useChartColors()

  useEffect(() => {
    api.months().then(({ months: list }) => {
      setMonths(list)
      setMonth((current) => (current && list.includes(current) ? current : list[0] || currentMonth()))
      if (!list.length) setLoading(false)
    }).catch((err) => { onNotice({ type: 'error', text: err.message }); setLoading(false) })
  }, [version, onNotice])

  useEffect(() => {
    if (!month) return
    setLoading(true)
    const before = previousMonth(month)
    Promise.all([api.summary(month), months.includes(before) ? api.summary(before) : Promise.resolve(null)])
      .then(([now, prev]) => { setSummary(now); setPrevious(prev) })
      .catch((err) => onNotice({ type: 'error', text: err.message }))
      .finally(() => setLoading(false))
  }, [month, months, version, onNotice])

  const sendReport = async () => {
    setSending(true)
    try {
      const { sent_to: sentTo } = await api.emailReport(month)
      onNotice({ type: 'ok', text: `${monthLabel(month)} report sent to ${sentTo}.` })
      onStatusChange()
    } catch (err) {
      onNotice({ type: 'error', text: err.message })
    } finally {
      setSending(false)
    }
  }

  if (status && !status.gmail.connected && !months.length) {
    return (
      <section className="empty-state">
        <h2>Connect your Gmail to begin</h2>
        <p>SpendLens reads your bank alerts, UPI messages and receipts and shows where your money goes each month.</p>
        <button className="btn primary" onClick={goToSettings}>Connect in Settings</button>
      </section>
    )
  }
  if (!loading && !months.length) {
    return (
      <section className="empty-state">
        <h2>No spending found yet</h2>
        <p>Scan a date range in Settings to read your past emails.</p>
        <button className="btn primary" onClick={goToSettings}>Scan emails</button>
      </section>
    )
  }

  const monthIndex = months.indexOf(month)   // months are newest first
  const categories = summary?.categories || []
  const positive = categories.filter((c) => c.amount > 0)
  const slices = pieSlices(positive, theme)
  const pieTotal = positive.reduce((sum, c) => sum + c.amount, 0)
  const colourOf = Object.fromEntries(slices.map((s) => [s.name, s.color]))
  const banks = summary?.banks || []
  const merchants = (summary?.top_merchants || []).slice(0, 6)
  const alreadySent = status?.sent_months?.includes(month)
  const topBank = banks.find((b) => b.name !== NO_BANK)

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <div className="eyebrow">Monthly overview</div>
          <div className="title-row">
            <h1>{month ? monthLabel(month) : '—'}</h1>
            <div className="month-nav">
              <button className="icon-btn" onClick={() => setMonth(months[monthIndex + 1])}
                disabled={monthIndex < 0 || monthIndex >= months.length - 1} aria-label="Previous month">‹</button>
              <button className="icon-btn" onClick={() => setMonth(months[monthIndex - 1])}
                disabled={monthIndex <= 0} aria-label="Next month">›</button>
            </div>
          </div>
        </div>
        <div className="head-actions">
          {alreadySent && <span className="pill ok">Report emailed</span>}
          <button className="btn" onClick={sendReport} disabled={sending || !status?.gmail?.connected}>
            {sending ? 'Sending…' : alreadySent ? 'Email report again' : 'Email monthly report'}
          </button>
        </div>
      </header>

      {summary && (
        <>
          <section className="metrics">
            <div className="metric hero">
              <span className="metric-label">Total spent</span>
              <span className="metric-value">{inr(summary.total)}</span>
              <Change now={summary.total} before={previous?.total} month={month} />
            </div>
            <div className="metric">
              <span className="metric-label">Payments</span>
              <span className="metric-value">{summary.count}</span>
              <span className="metric-sub">avg {inr(summary.count ? Math.round(summary.spent / summary.count) : 0)}</span>
            </div>
            <div className="metric">
              <span className="metric-label">Top category</span>
              <span className="metric-value text">{positive[0]?.name || '—'}</span>
              <span className="metric-sub">{positive[0] ? `${inr(positive[0].amount)} · ${pct(positive[0].amount, pieTotal)}%` : ''}</span>
            </div>
            <div className="metric">
              <span className="metric-label">Refunds</span>
              <span className="metric-value">{inr(summary.refunds)}</span>
              <span className="metric-sub">{summary.refunds ? 'already subtracted' : 'none this month'}</span>
            </div>
          </section>

          <div className="dash-grid">
            <div className="span-7 column">
            <section className="panel">
              <div className="panel-head">
                <h2>Where it went</h2>
                <span className="panel-note">Hover a slice for details · click to see spendings</span>
              </div>
              {positive.length ? (
                <div className="breakdown">
                  <div className="pie-box">
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart>
                        <Pie data={slices} dataKey="amount" nameKey="name" cx="50%" cy="50%" outerRadius="96%"
                          startAngle={90} endAngle={-270} stroke={theme.surface} strokeWidth={2}
                          isAnimationActive={false}
                          onClick={(slice) => slice?.name !== OTHERS && onOpenList({ month, category: slice.name })}>
                          {slices.map((s) => (
                            <Cell key={s.name} fill={s.color} style={{ cursor: s.folded ? 'default' : 'pointer', outline: 'none' }} />
                          ))}
                        </Pie>
                        <Tooltip content={<ChartTooltip total={pieTotal} />} />
                      </PieChart>
                    </ResponsiveContainer>
                  </div>
                  <ul className="legend">
                    {categories.map((c) => (
                      <li key={c.name}>
                        <button className="legend-row" onClick={() => onOpenList({ month, category: c.name })}>
                          <span className="swatch" aria-hidden="true"
                            style={{ background: colourOf[c.name] || (c.amount > 0 ? theme.othersSlice : 'transparent') }} />
                          <span className="legend-name">{c.name}</span>
                          <span className="legend-amount">{inr(c.amount)}</span>
                          <span className="legend-share">{c.amount > 0 ? `${pct(c.amount, pieTotal)}%` : '—'}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : <p className="empty-text">{loading ? 'Loading…' : 'No spending this month.'}</p>}
            </section>

              <section className="panel">
                <div className="panel-head">
                  <h2>By bank</h2>
                  {topBank && <span className="panel-note">{topBank.name} leads</span>}
                </div>
                <RankedList rows={banks} max={Math.max(1, ...banks.map((b) => b.amount))} total={pieTotal}
                  mutedName={NO_BANK} emptyText="No spending this month."
                  onPick={(name) => onOpenList({ month, bank: name })} />
                {banks.some((b) => b.name === NO_BANK) && (
                  <p className="footnote">“Not identified” means no email for that payment said which bank paid.</p>
                )}
              </section>
            </div>

            <div className="span-5 column">

              <section className="panel">
                <div className="panel-head">
                  <h2>Top merchants</h2>
                  <button className="text-btn" onClick={() => onOpenList({ month })}>All spendings →</button>
                </div>
                <RankedList rows={merchants} max={merchants[0]?.amount || 1} total={pieTotal}
                  emptyText="No merchants identified this month."
                  onPick={(name) => onOpenList({ month, merchant: name })} />
              </section>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
