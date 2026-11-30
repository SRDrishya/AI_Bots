async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: options.body ? { 'Content-Type': 'application/json' } : undefined,
    ...options,
  })
  let data = null
  try {
    data = await response.json()
  } catch {
    // empty or non-JSON body
  }
  if (!response.ok) {
    const detail = data?.detail
    const message = typeof detail === 'string' ? detail
      : Array.isArray(detail) ? detail.map((d) => d.msg).join('; ')
      : `Request failed (${response.status})`
    throw new Error(message)
  }
  return data
}

const query = (params) => {
  const clean = Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
  return clean.length ? `?${new URLSearchParams(clean)}` : ''
}

export const api = {
  status: () => request('/api/status'),
  months: () => request('/api/months'),
  banks: () => request('/api/banks'),
  summary: (month) => request(`/api/summary${query({ month })}`),
  transactions: (filters) => request(`/api/transactions${query(filters)}`),
  categories: () => request('/api/categories'),
  saveCategories: (categories, renames) =>
    request('/api/categories', { method: 'PUT', body: JSON.stringify({ categories, renames }) }),
  syncRange: (start, end, rescan = false) =>
    request('/api/sync', { method: 'POST', body: JSON.stringify({ start, end, rescan }) }),
  syncLatest: () => request('/api/sync/latest', { method: 'POST' }),
  emailReport: (month) => request(`/api/reports/${month}/email`, { method: 'POST' }),
  disconnect: () => request('/api/disconnect', { method: 'POST' }),
  connectUrl: '/api/oauth/google/start',
}
