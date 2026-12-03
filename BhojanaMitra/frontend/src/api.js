/** Error from the backend. `detail` is the backend's code object (if any); the UI picks the wording. */
export class ApiError extends Error {
  constructor(status, detail) {
    super(`Request failed (${status})`)
    this.status = status
    this.detail = detail
  }
}

async function request(path, options = {}) {
  let response
  try {
    response = await fetch(path, options)
  } catch {
    throw new ApiError(0, { reason: 'network' })
  }
  let data = null
  try {
    data = await response.json()
  } catch {
    // empty or non-JSON body
  }
  if (!response.ok) throw new ApiError(response.status, data?.detail)
  return data
}

export const api = {
  recipes: () => request('/api/recipes'),
  recipe: (id) => request(`/api/recipes/${encodeURIComponent(id)}`),
  /** One search box: dish names, ingredients or an idea. Returns {mode, results}. */
  search: (terms) => {
    const params = new URLSearchParams()
    terms.forEach((term) => params.append('terms', term))
    return request(`/api/search?${params}`)
  },
  uploadRules: () => request('/api/uploads/rules'),
  upload: (files) => {
    const form = new FormData()
    files.forEach((file) => form.append('files', file))
    return request('/api/uploads', { method: 'POST', body: form })
  },
  uploadStatus: (id) => request(`/api/uploads/${encodeURIComponent(id)}`),
  retryUpload: (id) => request(`/api/uploads/${encodeURIComponent(id)}/retry`, { method: 'POST' }),
}
