import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { GOES_WITH_MESSAGES } from '../messages.js'
import { useOpenRecipe } from '../recipeOpener.js'

/**
 * "Goes well with": side dishes for this recipe. Ones in the collection open their recipe; a missing
 * one is written by AI when tapped (about a minute) and then opens.
 */
export default function GoesWith({ recipe }) {
  const openRecipe = useOpenRecipe()
  const [dishes, setDishes] = useState([])
  const [writing, setWriting] = useState(null)   // name being written
  const [error, setError] = useState('')
  const key = `${recipe.library}/${recipe.id}`

  useEffect(() => {
    let current = true
    setError('')
    api.goesWith(recipe.library, recipe.id).then((list) => { if (current) setDishes(list) }).catch(() => {})
    return () => { current = false }
  }, [key])   // eslint-disable-line react-hooks/exhaustive-deps

  if (!dishes.length) return null

  const open = async (dish) => {
    setError('')
    if (dish.recipe) {
      try { openRecipe(await api.recipe(dish.recipe.library, dish.recipe.id)) } catch { setError(GOES_WITH_MESSAGES.openFailed) }
      return
    }
    setWriting(dish.name)
    try {
      const written = await api.openSideDish(recipe.library, recipe.id, dish.name)
      setDishes((list) => list.map((d) => (d.name === dish.name
        ? { ...d, recipe: { library: written.library, id: written.id, title: written.title } } : d)))
      openRecipe(written)
    } catch {
      setError(GOES_WITH_MESSAGES.writeFailed)
      setDishes((list) => list.map((d) => (d.name === dish.name ? { ...d, can_write: false } : d)))
    } finally {
      setWriting(null)
    }
  }

  return (
    <section className="goes-with">
      <h3>{GOES_WITH_MESSAGES.title}</h3>
      <div className="goes-with-list">
        {dishes.map((dish) => {
          if (!dish.recipe && !dish.can_write) {
            return <span key={dish.name} className="side-dish plain" title={GOES_WITH_MESSAGES.notYet}>{dish.name}</span>
          }
          const busy = writing === dish.name
          return (
            <button key={dish.name} type="button" disabled={Boolean(writing)}
              className={`side-dish ${dish.recipe ? 'has-recipe' : 'to-write'}`}
              title={dish.recipe ? GOES_WITH_MESSAGES.open(dish.recipe.title) : GOES_WITH_MESSAGES.write}
              onClick={() => open(dish)}>
              {busy ? GOES_WITH_MESSAGES.writing(dish.name) : `${dish.recipe ? '📖' : '✨'} ${dish.recipe?.title ?? dish.name}`}
            </button>
          )
        })}
      </div>
      {error && <p className="goes-with-error">{error}</p>}
    </section>
  )
}
