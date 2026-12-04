import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { DIET_FILTER, LIBRARY_LABELS, LOAD_RECIPES_FAILED } from '../messages.js'
import DietFilter, { matchesDiet, useDietPreference } from './DietFilter.jsx'
import { DietBadge, LibraryLabel, recipeKey } from './RecipeCard.jsx'
import RecipeView from './RecipeView.jsx'
import TimeBadge from './TimeBadge.jsx'
import UploadRecipes from './UploadRecipes.jsx'

const REFRESH_MS = 30000   // pick up recipes added in other tabs or by other people
const FILTERS = {
  all: () => true,
  uploaded: (recipe) => recipe.added_by_me,
  saved: (recipe) => recipe.saved,
}

/**
 * My recipes: the ones you uploaded and shared recipes you saved. A list on the left; the recipe
 * you click opens on the right. `changes` bumps when a recipe is saved or removed elsewhere.
 */
export default function RecipeLibrary({ changes = 0 }) {
  const [recipes, setRecipes] = useState([])
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState('all')
  const [diet, setDiet] = useDietPreference()
  const [selected, setSelected] = useState(null)   // the recipe shown on the right
  const panelRef = useRef(null)

  const refresh = useCallback(async () => {
    try {
      const list = await api.recipes()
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
  }, [])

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

  // The tabs count within the chosen diet, so the numbers match what the list shows.
  const forDiet = recipes.filter((recipe) => matchesDiet(recipe, diet))
  const shown = forDiet.filter(FILTERS[filter])
  const count = (name) => forDiet.filter(FILTERS[name]).length
  const selectedKey = selected ? recipeKey(selected) : null

  return (
    <section>
      <UploadRecipes onRecipesAdded={refresh} />
      {error && <div className="notice">{error}</div>}

      {loaded && !error && recipes.length === 0 && (
        <div className="empty">
          Nothing here yet. Upload your own recipe above, or find one on the home page and save it.
        </div>
      )}

      {recipes.length > 0 && (
        <div className="library-split">
          <div className="library-list">
            <div className="filter-tabs" role="tablist" aria-label="Which recipes">
              {Object.keys(FILTERS).map((name) => (
                <button
                  key={name}
                  type="button"
                  role="tab"
                  aria-selected={filter === name}
                  className={filter === name ? 'active' : ''}
                  onClick={() => setFilter(name)}
                >
                  {LIBRARY_LABELS.filters[name]} <span className="count">{count(name)}</span>
                </button>
              ))}
            </div>
            <DietFilter value={diet} onChange={setDiet} />

            {shown.length === 0 && (
              <div className="empty">
                {/* This tab has recipes, just none of the chosen diet? Say so; else the tab's own message. */}
                {diet !== 'any' && recipes.some(FILTERS[filter])
                  ? DIET_FILTER.emptyList(diet)
                  : LIBRARY_LABELS.emptyFilter[filter]}
              </div>
            )}
            <ul className="recipe-list">
              {shown.map((recipe) => {
                const key = recipeKey(recipe)
                return (
                  <li key={key}>
                    <button
                      type="button"
                      className={`recipe-row ${key === selectedKey ? 'selected' : ''}`}
                      aria-current={key === selectedKey ? 'true' : undefined}
                      onClick={() => select(recipe)}
                    >
                      <span className="row-title">{recipe.title}</span>
                      <span className="row-badges">
                        <DietBadge recipe={recipe} /><TimeBadge recipe={recipe} /><LibraryLabel recipe={recipe} />
                      </span>
                    </button>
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
