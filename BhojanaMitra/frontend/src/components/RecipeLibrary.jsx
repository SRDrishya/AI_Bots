import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { BROWSE_MESSAGES, DIET_FILTER, LIBRARY_LABELS, LOAD_RECIPES_FAILED, SAVE_MESSAGES } from '../messages.js'
import DietFilter, { matchesDiet, useDietPreference } from './DietFilter.jsx'
import { AiWrittenBadge, DietBadge, LibraryLabel, recipeKey } from './RecipeCard.jsx'
import RecipeView from './RecipeView.jsx'
import RecipeImage from './RecipeImage.jsx'
import TimeBadge from './TimeBadge.jsx'
import UploadRecipes from './UploadRecipes.jsx'

const REFRESH_MS = 30000   // pick up recipes added in other tabs or by other people
const TABS = {             // My recipes only
  all: () => true,
  uploaded: (recipe) => recipe.added_by_me,
  saved: (recipe) => recipe.saved,
}

const canSave = (recipe) => recipe.library === 'shared' && !recipe.added_by_me

/** ☆ / ★ on a list row: save a shared recipe to My recipes (or remove it) without opening it. */
function BookmarkButton({ recipe, onToggle }) {
  const [busy, setBusy] = useState(false)
  if (!canSave(recipe)) return <span className="bookmark-space" />
  const label = recipe.saved ? SAVE_MESSAGES.removeShort : SAVE_MESSAGES.saveShort
  return (
    <button
      type="button"
      className={`bookmark ${recipe.saved ? 'is-saved' : ''}`}
      aria-pressed={recipe.saved}
      aria-label={`${label}: ${recipe.title}`}
      title={label}
      disabled={busy}
      onClick={async () => {
        setBusy(true)
        try { await onToggle(recipe) } finally { setBusy(false) }
      }}
    >
      {recipe.saved ? '★' : '☆'}
    </button>
  )
}

/**
 * A list of recipes on the left; the one you click opens on the right.
 *   scope="mine": My recipes - what you uploaded and shared recipes you saved, with the upload box.
 *   scope="all":  Browse - everything you can see, to look through and save.
 * `changes` bumps when a recipe is saved or removed elsewhere (e.g. from a search pop-up).
 */
export default function RecipeLibrary({ scope = 'mine', changes = 0 }) {
  const browsing = scope === 'all'
  const [recipes, setRecipes] = useState([])
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState('')
  const [tab, setTab] = useState('all')
  const [nameFilter, setNameFilter] = useState('')
  const [diet, setDiet] = useDietPreference()
  const [selected, setSelected] = useState(null)   // the recipe shown on the right
  const [saveError, setSaveError] = useState('')
  const panelRef = useRef(null)

  const refresh = useCallback(async () => {
    try {
      const list = await api.recipes(scope)
      setRecipes(list)
      // Keep the open recipe up to date. If it left My recipes (removed from saved), it stays open
      // so it can be saved again.
      setSelected((current) => (current && list.find((r) => recipeKey(r) === recipeKey(current))) || current)
      setError('')
    } catch {
      setError(LOAD_RECIPES_FAILED)
    } finally {
      setLoaded(true)
    }
  }, [scope])

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, REFRESH_MS)
    return () => clearInterval(timer)
  }, [refresh])

  useEffect(() => { if (changes) refresh() }, [changes, refresh])

  const select = (recipe) => {
    setSelected(recipe)
    // On narrow screens the panel is below the list: bring it into view.
    if (window.matchMedia('(max-width: 860px)').matches) {
      requestAnimationFrame(() => panelRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
    } else {
      panelRef.current?.scrollTo({ top: 0 })
    }
  }

  const recipeChanged = (recipe) => {
    setSelected(recipe)
    refresh()
  }

  const toggleSaved = async (recipe) => {
    setSaveError('')
    try {
      const updated = await api.setSaved(recipe.id, !recipe.saved)
      setRecipes((list) => list.map((r) => (recipeKey(r) === recipeKey(updated) ? updated : r)))
      setSelected((current) => (current && recipeKey(current) === recipeKey(updated) ? updated : current))
      if (!browsing) refresh()   // in My recipes, an unsaved recipe leaves the list
    } catch {
      setSaveError(SAVE_MESSAGES.failed)
    }
  }

  // Tabs count within the chosen diet and name filter, so the numbers match what the list shows.
  const needle = nameFilter.trim().toLowerCase()
  const filtered = recipes.filter((recipe) => matchesDiet(recipe, diet)
    && (!needle || recipe.title.toLowerCase().includes(needle)))
  const shown = browsing ? filtered : filtered.filter(TABS[tab])
  const count = (name) => filtered.filter(TABS[name]).length
  const selectedKey = selected ? recipeKey(selected) : null

  const emptyMessage = () => {
    if (needle) return BROWSE_MESSAGES.noName(nameFilter.trim())
    if (browsing) return DIET_FILTER.emptyList(diet)
    // This tab has recipes, just none of the chosen diet? Say so; else the tab's own message.
    return diet !== 'any' && recipes.some(TABS[tab]) ? DIET_FILTER.emptyList(diet) : LIBRARY_LABELS.emptyFilter[tab]
  }

  return (
    <section>
      {!browsing && <UploadRecipes onRecipesAdded={refresh} />}
      {error && <div className="notice">{error}</div>}

      {loaded && !error && recipes.length === 0 && (
        <div className="empty">
          {browsing ? BROWSE_MESSAGES.nothing : (
            <>
              {LIBRARY_LABELS.nothingYet}{' '}
              <Link to="/browse">{LIBRARY_LABELS.goBrowse}</Link>
            </>
          )}
        </div>
      )}

      {recipes.length > 0 && (
        <div className="library-split">
          <div className="library-list">
            {!browsing && (
              <div className="filter-tabs" role="tablist" aria-label="Which recipes">
                {Object.keys(TABS).map((name) => (
                  <button
                    key={name}
                    type="button"
                    role="tab"
                    aria-selected={tab === name}
                    className={tab === name ? 'active' : ''}
                    onClick={() => setTab(name)}
                  >
                    {LIBRARY_LABELS.filters[name]} <span className="count">{count(name)}</span>
                  </button>
                ))}
              </div>
            )}
            <input
              type="search"
              className="name-filter"
              value={nameFilter}
              onChange={(event) => setNameFilter(event.target.value)}
              placeholder={BROWSE_MESSAGES.namePlaceholder}
              aria-label={BROWSE_MESSAGES.namePlaceholder}
            />
            <div className="list-tools">
              <DietFilter value={diet} onChange={setDiet} />
              {browsing && <span className="list-count">{BROWSE_MESSAGES.count(shown.length)}</span>}
            </div>
            {saveError && <div className="notice">{saveError}</div>}

            {shown.length === 0 && <div className="empty">{emptyMessage()}</div>}
            <ul className="recipe-list">
              {shown.map((recipe) => {
                const key = recipeKey(recipe)
                return (
                  <li key={key} className={key === selectedKey ? 'selected' : ''}>
                    <button
                      type="button"
                      className="recipe-row"
                      aria-current={key === selectedKey ? 'true' : undefined}
                      onClick={() => select(recipe)}
                    >
                      <RecipeImage recipe={recipe} size="thumb" />
                      <span className="row-text">
                      <span className="title-line">
                        <span className="row-title">{recipe.title}</span>
                        <DietBadge recipe={recipe} />
                      </span>
                      <span className="row-badges">
                        <TimeBadge recipe={recipe} /><LibraryLabel recipe={recipe} /><AiWrittenBadge recipe={recipe} />
                      </span>
                      </span>
                    </button>
                    <BookmarkButton recipe={recipe} onToggle={toggleSaved} />
                  </li>
                )
              })}
            </ul>
          </div>

          <div className="library-panel" ref={panelRef} aria-live="polite">
            {selected
              ? <article className="recipe-panel"><RecipeView recipe={selected} onRecipeChanged={recipeChanged} /></article>
              : <div className="panel-empty">👈 {LIBRARY_LABELS.pick}</div>}
          </div>
        </div>
      )}
    </section>
  )
}
