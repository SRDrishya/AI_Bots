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
    throw new Error(typeof detail === 'string' ? detail : `Request failed (${response.status})`)
  }
  return data
}

export const api = {
  library: () => request('/api/library'),
  recipes: () => request('/api/recipes'),
  recipe: (id) => request(`/api/recipes/${encodeURIComponent(id)}`),
  scanNow: () => request('/api/library/scan', { method: 'POST' }),
}
