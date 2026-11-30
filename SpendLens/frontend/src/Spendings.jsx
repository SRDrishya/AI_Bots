import { useEffect, useState } from 'react'
import { api } from './api.js'
import { SOURCE_LABELS, dateLabel, inr, monthLabel } from './format.js'

const EMPTY = { month: '', category: '', bank: '', source: '', merchant: '', min_amount: '', max_amount: '', q: '' }

function useDebounced(value, delay = 300) {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])
  return debounced
}

export default function Spendings({ version, initialFilters }) {
  const [filters, setFilters] = useState({ ...EMPTY, ...initialFilters })
  const [months, setMonths] = useState([])
  const [categories, setCategories] = useState([])
  const [banks, setBanks] = useState([])
  const [result, setResult] = useState({ transactions: [], net_total: 0 })
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const applied = useDebounced(filters)

  useEffect(() => {
    api.months().then(({ months: list }) => setMonths(list)).catch(() => {})
    api.banks().then(({ banks: list }) => setBanks(list)).catch(() => {})
    api.categories().then(({ categories: list }) => setCategories(list.map((c) => c.name))).catch(() => {})
  }, [version])

  useEffect(() => {
    setLoading(true)
    api.transactions(applied)
      .then((data) => { setResult(data); setError('') })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false))
  }, [applied, version])

  const set = (key) => (e) => setFilters((f) => ({ ...f, [key]: e.target.value }))
  const active = Object.entries(filters).some(([, v]) => v !== '')
  const debits = result.transactions.filter((t) => t.kind === 'debit').length
  const scope = [filters.month && monthLabel(filters.month), filters.category, filters.bank, filters.merchant]
    .filter(Boolean).join(' · ')

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <div className="eyebrow">Transactions</div>
          <h1>Spendings</h1>
          <div className="page-sub">{scope || 'All months, all categories'}</div>
        </div>
        <div className="head-total">
          <span className="metric-label">{debits} payment{debits === 1 ? '' : 's'} · net</span>
          <span className="head-total-value">{inr(result.net_total)}</span>
        </div>
      </header>

      <section className="panel filters" aria-label="Filters">
        <label className="field">
          <span>Month</span>
          <select value={filters.month} onChange={set('month')}>
            <option value="">All months</option>
            {months.map((m) => <option key={m} value={m}>{monthLabel(m)}</option>)}
          </select>
        </label>
        <label className="field">
          <span>Category</span>
          <select value={filters.category} onChange={set('category')}>
            <option value="">All categories</option>
            {categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <label className="field">
          <span>Bank</span>
          <select value={filters.bank} onChange={set('bank')}>
            <option value="">All banks</option>
            {banks.map((b) => <option key={b} value={b}>{b}</option>)}
          </select>
        </label>
        <label className="field">
          <span>Source</span>
          <select value={filters.source} onChange={set('source')}>
            <option value="">All sources</option>
            {Object.entries(SOURCE_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        <label className="field">
          <span>Merchant</span>
          <input value={filters.merchant} onChange={set('merchant')} placeholder="e.g. Swiggy" />
        </label>
        <label className="field narrow">
          <span>Min ₹</span>
          <input type="number" min="0" value={filters.min_amount} onChange={set('min_amount')} />
        </label>
        <label className="field narrow">
          <span>Max ₹</span>
          <input type="number" min="0" value={filters.max_amount} onChange={set('max_amount')} />
        </label>
        <label className="field grow">
          <span>Search</span>
          <input type="search" value={filters.q} onChange={set('q')} placeholder="Merchant, bank, subject or sender" />
        </label>
        {active && <button className="text-btn clear" onClick={() => setFilters(EMPTY)}>Clear filters</button>}
      </section>

      <section className="panel flush">
        {error && <p className="error-text pad">{error}</p>}
        {!error && !loading && !result.transactions.length && (
          <p className="empty-text pad">No spendings match these filters.</p>
        )}
        {result.transactions.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Date</th><th>Merchant</th><th>Category</th><th>Bank</th><th>Source</th>
                  <th className="num">Amount</th><th aria-label="Email" />
                </tr>
              </thead>
              <tbody>
                {result.transactions.map((t) => (
                  <tr key={t.id}>
                    <td className="nowrap muted">{dateLabel(t.date)}</td>
                    <td>
                      <div className="cell-main">{t.merchant || <span className="muted">Unknown</span>}</div>
                      <div className="cell-sub clip" title={t.sources[0].subject}>{t.sources[0].subject}</div>
                    </td>
                    <td><span className="chip">{t.category}</span></td>
                    <td className="nowrap">{t.bank === 'Not identified' ? <span className="muted">—</span> : t.bank}</td>
                    <td className="nowrap muted">
                      {SOURCE_LABELS[t.source]}
                      {t.parsed_by === 'ai' && <span className="tag" title="Read by AI">AI</span>}
                    </td>
                    <td className="num nowrap amount">
                      {t.kind === 'refund'
                        ? <span className="refund">−{inr(t.amount)}<span className="tag">Refund</span></span>
                        : inr(t.amount)}
                    </td>
                    <td className="nowrap links">
                      {t.sources.map((s, i) => (
                        <a key={s.message_id} href={s.url} target="_blank" rel="noreferrer"
                          title={`${s.subject}\n${s.sender}`} className="email-link">
                          {i === 0 ? 'Open ↗' : `+${i}`}
                        </a>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}
