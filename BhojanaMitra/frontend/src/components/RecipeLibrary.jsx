import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import RecipeCard from './RecipeCard.jsx'
import RecipeDetail from './RecipeDetail.jsx'
import UploadRecipes from './UploadRecipes.jsx'
import { LOAD_RECIPES_FAILED } from '../messages.js'

const REFRESH_MS = 30000   // pick up recipes added in other tabs or on the server

export default function RecipeLibrary() {
  const [recipes, setRecipes] = useState([])
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState('')
  const [openRecipe, setOpenRecipe] = useState(null)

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

  return (
    <>
      <h2 className="section-title" id="library">My recipes</h2>
      <section>
        <UploadRecipes onRecipesAdded={refresh} />
        {error && <div className="notice">{error}</div>}

        <div className="recipe-grid">
          {loaded && !error && recipes.length === 0 && (
            <div className="empty">No recipes yet. Upload one above and it will show up here.</div>
          )}
          {recipes.map((recipe) => (
            <RecipeCard key={recipe.id} recipe={recipe} onOpen={() => setOpenRecipe(recipe)} />
          ))}
        </div>
      </section>

      {openRecipe && <RecipeDetail recipe={openRecipe} onClose={() => setOpenRecipe(null)} />}
    </>
  )
}
