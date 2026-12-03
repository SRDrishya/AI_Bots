import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import { LIBRARY_LABELS, LOAD_RECIPES_FAILED } from '../messages.js'
import RecipeCard, { recipeKey } from './RecipeCard.jsx'
import UploadRecipes from './UploadRecipes.jsx'

const REFRESH_MS = 30000   // pick up recipes added in other tabs or by other people
const FILTERS = ['all', 'mine', 'shared']

export default function RecipeLibrary({ onOpenRecipe }) {
  const [recipes, setRecipes] = useState([])
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState('all')

  const refresh = useCallback(async () => {
    try {
      setRecipes(await api.recipes())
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

  const shown = filter === 'all' ? recipes : recipes.filter((r) => r.library === filter)
  const count = (name) => (name === 'all' ? recipes.length : recipes.filter((r) => r.library === name).length)

  return (
    <section>
      <UploadRecipes onRecipesAdded={refresh} />
      {error && <div className="notice">{error}</div>}

      {recipes.length > 0 && (
        <div className="filter-tabs" role="tablist" aria-label="Which recipes">
          {FILTERS.map((name) => (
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
      )}

      <div className="recipe-grid">
        {loaded && !error && recipes.length === 0 && (
          <div className="empty">No recipes yet. Upload one above and it will show up here.</div>
        )}
        {loaded && recipes.length > 0 && shown.length === 0 && (
          <div className="empty">{LIBRARY_LABELS.emptyFilter[filter]}</div>
        )}
        {shown.map((recipe) => (
          <RecipeCard key={recipeKey(recipe)} recipe={recipe} onOpen={() => onOpenRecipe(recipe)} />
        ))}
      </div>
    </section>
  )
}
