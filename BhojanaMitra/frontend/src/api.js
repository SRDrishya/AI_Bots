import { currentToken } from './auth.jsx'
import { auth } from './firebase.js'
import { signOut } from 'firebase/auth'

/** Error from the backend. `detail` is the backend's code object (if any); the UI picks the wording. */
export class ApiError extends Error {
  constructor(status, detail) {
    super(`Request failed (${status})`)
    this.status = status
    this.detail = detail
  }
}

async function request(path, options = {}) {
  const token = await currentToken()
  const headers = { ...(options.headers ?? {}) }
  if (token) headers.Authorization = `Bearer ${token}`
  let response
  try {
    response = await fetch(path, { ...options, headers })
  } catch {
    throw new ApiError(0, { reason: 'network' })
  }
  let data = null
  try {
    data = await response.json()
  } catch {
    // empty or non-JSON body
  }
  if (response.status === 401 && auth?.currentUser) {
    // The backend no longer accepts this sign-in (e.g. account removed): sign out, back to the login page.
    signOut(auth)
  }
  if (!response.ok) throw new ApiError(response.status, data?.detail)
  return data
}

export const api = {
  me: () => request('/api/me'),
  recipes: () => request('/api/recipes'),
  recipe: (library, id) => request(`/api/recipes/${encodeURIComponent(library)}/${encodeURIComponent(id)}`),
  /** One search box: dish names, ingredients or an idea. Returns {mode, results}. */
  search: (terms) => {
    const params = new URLSearchParams()
    terms.forEach((term) => params.append('terms', term))
    return request(`/api/search?${params}`)
  },
  uploadRules: () => request('/api/uploads/rules'),
  /** visibility: 'private' (only me) or 'shared' (everyone). */
  upload: (files, visibility) => {
    const form = new FormData()
    files.forEach((file) => form.append('files', file))
    form.append('visibility', visibility)
    return request('/api/uploads', { method: 'POST', body: form })
  },
  uploadStatus: (id) => request(`/api/uploads/${encodeURIComponent(id)}`),
  retryUpload: (id) => request(`/api/uploads/${encodeURIComponent(id)}/retry`, { method: 'POST' }),
}
