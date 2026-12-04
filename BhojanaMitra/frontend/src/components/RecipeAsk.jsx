import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { ASK_MESSAGES } from '../messages.js'
import AskChat from './AskChat.jsx'

/** "Ask about this recipe" at the end of a recipe. Opens on a click and continues any earlier chat. */
export default function RecipeAsk({ recipe }) {
  const [open, setOpen] = useState(false)
  const [chat, setChat] = useState(null)
  const [loading, setLoading] = useState(false)
  const [suggestions, setSuggestions] = useState([])
  const key = `${recipe.library}/${recipe.id}`

  // Another recipe is shown: close the box; its own chat loads when opened.
  useEffect(() => { setOpen(false); setChat(null) }, [key])

  useEffect(() => {
    if (!open) return undefined
    let current = true
    setLoading(true)
    Promise.all([
      api.recipeChat(recipe.library, recipe.id).catch(() => null),   // no earlier chat: asking still works
      api.askQuestions(recipe).catch(() => []),
    ]).then(([found, questions]) => {
      if (!current) return
      setChat(found)
      setSuggestions(questions)
      setLoading(false)
    })
    return () => { current = false }
  }, [open, key])   // eslint-disable-line react-hooks/exhaustive-deps

  if (!open) {
    return (
      <button type="button" className="btn btn-ghost ask-open" onClick={() => setOpen(true)}>
        {ASK_MESSAGES.aboutRecipe}
      </button>
    )
  }
  return (
    <section className="recipe-ask" aria-label={ASK_MESSAGES.aboutRecipe}>
      <h3>{ASK_MESSAGES.aboutRecipe}</h3>
      {!loading && (
        <AskChat
          chat={chat}
          onChat={setChat}
          recipe={recipe}
          suggestions={suggestions}
          placeholder={ASK_MESSAGES.recipePlaceholder}
          autoFocus
        />
      )}
      <p className="ask-hint">{ASK_MESSAGES.aboutRecipeHint}</p>
    </section>
  )
}
