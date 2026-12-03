import { useEffect, useRef } from 'react'
import { DIET_LABEL, recipeMeta } from './recipeText.js'
import { LibraryLabel } from './RecipeCard.jsx'
import TimeBadge from './TimeBadge.jsx'

/** `have` (optional, from a search): ingredient names you already have; they get a tick. */
export default function RecipeDetail({ recipe, have = null, onClose }) {
  const dialogRef = useRef(null)
  const haveSet = have ? new Set(have) : null

  useEffect(() => {
    const dialog = dialogRef.current
    dialog.showModal()
    return () => dialog.close()
  }, [])

  const meta = [recipe.diet ? DIET_LABEL[recipe.diet] : null, recipeMeta(recipe)].filter(Boolean).join(' · ')

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="detailTitle"
      onClose={onClose}
      onClick={(event) => { if (event.target === dialogRef.current) onClose() }}  // backdrop click
    >
      <div className="detail-head">
        <button className="close-btn" aria-label="Close" onClick={onClose}>×</button>
        <h2 id="detailTitle">{recipe.title}</h2>
        <div className="card-badges"><TimeBadge recipe={recipe} large /><LibraryLabel recipe={recipe} /></div>
        <p>{recipe.description ? `${recipe.description} — ${meta}` : meta}</p>
        <div className="tags">{recipe.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>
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
      </div>
    </dialog>
  )
}
