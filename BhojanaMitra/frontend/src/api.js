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
  /** scope: 'mine' (My recipes) or 'all' (everything you can see, for browsing). */
  recipes: (scope = 'mine') => request(`/api/recipes?scope=${encodeURIComponent(scope)}`),
  recipe: (library, id) => request(`/api/recipes/${encodeURIComponent(library)}/${encodeURIComponent(id)}`),
  /** Save a shared recipe to My recipes (saved=true) or take it out (false). Returns the recipe. */
  setSaved: (id, saved) => request(`/api/saved/${encodeURIComponent(id)}`, { method: saved ? 'PUT' : 'DELETE' }),
  /** One search box: dish names, ingredients or an idea. diet: 'any' | 'veg' | 'non-veg'.
   *  Returns {mode, results}. */
  search: (terms, diet = 'any') => {
    const params = new URLSearchParams()
    terms.forEach((term) => params.append('terms', term))
    if (diet !== 'any') params.set('diet', diet)
    return request(`/api/search?${params}`)
  },
  /** Ask a cooking question. {question, chatId?, recipe?: {library, id}, diet?}. Returns the whole chat. */
  ask: ({ question, chatId = null, recipe = null, diet = 'any' }) => request('/api/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      question,
      chat_id: chatId,
      recipe: recipe ? { library: recipe.library, id: recipe.id } : null,
      diet: diet === 'any' ? null : diet,
    }),
  }),
  /** A few questions to start with: for one recipe ({library, id}) or general ones. */
  askQuestions: (recipe = null) => request(recipe
    ? `/api/ask/questions?library=${encodeURIComponent(recipe.library)}&recipe_id=${encodeURIComponent(recipe.id)}`
    : '/api/ask/questions'),
  /** Your saved chats, most recent first (summaries, no messages). */
  chats: () => request('/api/chats'),
  chat: (id) => request(`/api/chats/${encodeURIComponent(id)}`),
  /** Your chat about one recipe, or null. */
  recipeChat: (library, id) =>
    request(`/api/chats/for-recipe/${encodeURIComponent(library)}/${encodeURIComponent(id)}`),
  deleteChat: (id) => request(`/api/chats/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** 👍 (helpful=true) or 👎 on the answer at `index` in a chat. Returns the chat. */
  feedback: (chatId, index, helpful) => request(
    `/api/chats/${encodeURIComponent(chatId)}/messages/${index}/feedback`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ helpful }) },
  ),
  // Admins: new questions waiting for review, and approved ones.
  reviewList: () => request('/api/admin/review'),
  approveQuestion: (id, question, answer) => request(`/api/admin/review/${encodeURIComponent(id)}/approve`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question, answer }),
  }),
  rejectQuestion: (id) => request(`/api/admin/review/${encodeURIComponent(id)}/reject`, { method: 'POST' }),
  learnedList: () => request('/api/admin/learned'),
  removeLearned: (id) => request(`/api/admin/learned/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** A recipe ready to cook for `people` (null: as written): scaled amounts, ingredients per step. */
  cookPlan: (library, id, people = null) => request(
    `/api/recipes/${encodeURIComponent(library)}/${encodeURIComponent(id)}/cook${people ? `?people=${people}` : ''}`),
  /** Your unfinished cooking session, or null. */
  cooking: () => request('/api/cooking'),
  saveCooking: (session) => request('/api/cooking', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(session),
  }),
  endCooking: () => request('/api/cooking', { method: 'DELETE' }),
  timers: () => request('/api/timers'),
  saveTimers: (timers) => request('/api/timers', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(timers),
  }),
  /** Side dishes for a recipe: [{name, recipe: {library, id, title} | null, can_write}]. */
  goesWith: (library, id) => request(`/api/recipes/${encodeURIComponent(library)}/${encodeURIComponent(id)}/goes-with`),
  /** Open a side dish: its recipe, written by AI first if it's not in the collection. */
  openSideDish: (library, id, name) => request(
    `/api/recipes/${encodeURIComponent(library)}/${encodeURIComponent(id)}/goes-with`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) },
  ),
  aiRecipes: () => request('/api/admin/ai-recipes'),
  removeAiRecipe: (id) => request(`/api/admin/ai-recipes/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  /** Replace a recipe's picture with a photo (or remove the photo). Returns the recipe. */
  uploadPhoto: (library, id, file) => {
    const form = new FormData()
    form.append('file', file)
    return request(`/api/recipes/${encodeURIComponent(library)}/${encodeURIComponent(id)}/image`, { method: 'POST', body: form })
  },
  /** Openly licensed photos for a recipe: {query, results: [{id, title, thumbnail, credit}]}. */
  photoSearch: (library, id, q = '') => request(
    `/api/recipes/${encodeURIComponent(library)}/${encodeURIComponent(id)}/photo-search${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  /** Use a found photo as the recipe's picture. Returns the recipe. */
  pickPhoto: (library, id, photoId) => request(`/api/recipes/${encodeURIComponent(library)}/${encodeURIComponent(id)}/image/pick`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ photo_id: photoId }),
  }),
  photosNeeded: () => request('/api/admin/photos-needed'),
  removePhoto: (library, id) =>
    request(`/api/recipes/${encodeURIComponent(library)}/${encodeURIComponent(id)}/image`, { method: 'DELETE' }),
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
