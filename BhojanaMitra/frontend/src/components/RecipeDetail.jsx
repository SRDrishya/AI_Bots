import { useEffect, useRef } from 'react'
import { DIET_LABEL, recipeMeta } from './recipeText.js'

export default function RecipeDetail({ recipe, onClose }) {
  const dialogRef = useRef(null)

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
        <p>{recipe.description ? `${recipe.description} — ${meta}` : meta}</p>
        <div className="tags">{recipe.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>
      </div>

      <div className="detail-body">
        <h3>Ingredients</h3>
        <ul className="ingredients">
          {recipe.ingredients.map((item, index) => {
            const amount = [item.quantity, item.unit].filter(Boolean).join(' ')
            return (
              <li key={index}>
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
        <p className="optional">Read from {recipe.source_file} by {recipe.converted_by}</p>
      </div>
    </dialog>
  )
}
