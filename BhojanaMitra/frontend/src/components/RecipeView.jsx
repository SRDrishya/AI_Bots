import { useState } from 'react'
import { api } from '../api.js'
import { SAVE_MESSAGES } from '../messages.js'
import { recipeMeta } from './recipeText.js'
import { DietBadge, LibraryLabel } from './RecipeCard.jsx'
import RecipeAsk from './RecipeAsk.jsx'
import TimeBadge from './TimeBadge.jsx'

/** Save a shared recipe to My recipes, or take it out again. Your own recipes are there already. */
function SaveButton({ recipe, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  if (recipe.library !== 'shared' || recipe.added_by_me) return null

  const toggle = async () => {
    setBusy(true)
    setError('')
    try {
      onChanged?.(await api.setSaved(recipe.id, !recipe.saved))
    } catch {
      setError(SAVE_MESSAGES.failed)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="save-row">
      <button
        type="button"
        className={`save-btn ${recipe.saved ? 'is-saved' : ''}`}
        aria-pressed={recipe.saved}
        title={recipe.saved ? SAVE_MESSAGES.unsaveHint : undefined}
        disabled={busy}
        onClick={toggle}
      >
        {recipe.saved ? SAVE_MESSAGES.saved : SAVE_MESSAGES.save}
      </button>
      {error && <span className="save-error">{error}</span>}
    </div>
  )
}

/**
 * A whole recipe: heading, ingredients, steps and notes. Used in the pop-up and in the
 * My recipes side panel.
 *   have: ingredient names you already have (from a search); they get a tick.
 *   onRecipeChanged: gets the updated recipe after it's saved or removed from My recipes.
 *   headExtra: rendered in the heading (e.g. the pop-up's close button).
 */
export default function RecipeView({ recipe, have = null, onRecipeChanged, headExtra = null, titleId }) {
  const haveSet = have ? new Set(have) : null
  const meta = recipeMeta(recipe)

  return (
    <>
      <div className="detail-head">
        {headExtra}
        <h2 id={titleId}>{recipe.title}</h2>
        <div className="card-badges">
          <DietBadge recipe={recipe} /><TimeBadge recipe={recipe} large /><LibraryLabel recipe={recipe} />
        </div>
        <p>{[recipe.description, meta].filter(Boolean).join(' — ')}</p>
        <div className="tags">{recipe.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>
        <SaveButton recipe={recipe} onChanged={onRecipeChanged} />
      </div>

      <div className="detail-body">
        <h3>Ingredients</h3>
        <ul className={`ingredients ${haveSet ? 'checklist' : ''}`}>
          {recipe.ingredients.map((item, index) => {
            const amount = [item.quantity, item.unit].filter(Boolean).join(' ')
            const status = !haveSet ? '' : haveSet.has(item.name) ? 'have' : item.optional ? '' : 'need'
            return (
              <li key={index} className={status}>
                {amount && <span className="qty">{amount} </span>}
                {item.name}
                {item.note && <span className="note">, {item.note}</span>}
                {item.optional && <span className="optional"> (optional)</span>}
              </li>
            )
          })}
        </ul>

        <h3>Steps</h3>
        <ol className="steps">
          {recipe.steps.map((step, index) => (
            <li key={index}>
              {step.text}
              {step.timer_minutes ? <span className="timer-badge">⏲ {step.timer_minutes} min</span> : null}
            </li>
          ))}
        </ol>

        {recipe.notes && (
          <>
            <h3>Notes</h3>
            <div className="notes-box">{recipe.notes}</div>
          </>
        )}

        <RecipeAsk recipe={recipe} />
      </div>
    </>
  )
}
