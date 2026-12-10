import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { COOK_MESSAGES, IMAGE_MESSAGES, SAVE_MESSAGES, TIMER_MESSAGES } from '../messages.js'
import { formatClock, isRinging, remainingMs, useTimers } from '../timers.jsx'
import { recipeMeta } from './recipeText.js'
import GoesWith from './GoesWith.jsx'
import { AiWrittenBadge, DietBadge, LibraryLabel } from './RecipeCard.jsx'
import RecipeAsk from './RecipeAsk.jsx'
import PhotoPicker from './PhotoPicker.jsx'
import RecipeImage from './RecipeImage.jsx'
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
/** The picture at the top, its credit, and (for whoever may change it) find / upload / remove. */
function RecipeHero({ recipe, onChanged, extra }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [picking, setPicking] = useState(false)
  const act = async (action) => {
    setBusy(true)
    setError('')
    try {
      onChanged?.(await action())
    } catch (failure) {
      setError(IMAGE_MESSAGES.errors[failure?.detail?.reason] ?? IMAGE_MESSAGES.failed)
    } finally {
      setBusy(false)
    }
  }
  const credit = recipe.image?.credit
  return (
    <>
      <div className="recipe-hero">
        <RecipeImage recipe={recipe} size="hero" />
        {extra}
        {recipe.can_change_image && (
          <div className="photo-actions">
            <button type="button" className="photo-btn" disabled={busy} onClick={() => setPicking((on) => !on)}>
              {recipe.image ? IMAGE_MESSAGES.change : IMAGE_MESSAGES.find}
            </button>
            <label className={`photo-btn ${busy ? 'busy' : ''}`}>
              {busy ? IMAGE_MESSAGES.uploading : IMAGE_MESSAGES.upload}
              <input type="file" accept="image/jpeg,image/png,image/webp" disabled={busy} hidden
                onChange={(event) => {
                  const file = event.target.files?.[0]
                  event.target.value = ''
                  if (file) act(() => api.uploadPhoto(recipe.library, recipe.id, file))
                }} />
            </label>
            {recipe.image && (
              <button type="button" className="photo-btn" disabled={busy}
                onClick={() => act(() => api.removePhoto(recipe.library, recipe.id))}>{IMAGE_MESSAGES.remove}</button>
            )}
          </div>
        )}
        {credit && (
          <a className="photo-credit-line" href={credit.url} target="_blank" rel="noreferrer noopener">{credit.text}</a>
        )}
        {error && <div className="photo-error">{error}</div>}
      </div>
      {picking && (
        <PhotoPicker recipe={recipe} onClose={() => setPicking(false)}
          onPicked={(updated) => { setPicking(false); onChanged?.(updated) }} />
      )}
    </>
  )
}

/** A step's time: tap to start a kitchen timer; shows the time left while it runs. */
function StepTimerBadge({ recipe, index, step }) {
  const timers = useTimers()
  const timer = timers?.timers.find((t) => t.recipe?.library === recipe.library && t.recipe?.id === recipe.id
    && t.recipe?.step === index)
  if (timer) {
    const ringing = isRinging(timer, timers.now)
    return (
      <span className={`timer-badge running ${ringing ? 'ringing' : ''}`}>
        {ringing ? TIMER_MESSAGES.done : TIMER_MESSAGES.running(formatClock(remainingMs(timer, timers.now)))}
      </span>
    )
  }
  return (
    <button type="button" className="timer-badge" title={TIMER_MESSAGES.startHint}
      onClick={() => timers?.start({ label: step.text, minutes: step.timer_minutes,
        recipe: { library: recipe.library, id: recipe.id, title: recipe.title, step: index } })}>
      {TIMER_MESSAGES.startShort(step.timer_minutes)}
    </button>
  )
}

export default function RecipeView({ recipe, have = null, onRecipeChanged, headExtra = null, titleId }) {
  const haveSet = have ? new Set(have) : null
  const meta = recipeMeta(recipe)

  return (
    <>
      <RecipeHero recipe={recipe} onChanged={onRecipeChanged} extra={headExtra} />
      <div className="detail-head">
        <h2 id={titleId}>{recipe.title}</h2>
        <div className="card-badges">
          <DietBadge recipe={recipe} /><TimeBadge recipe={recipe} large /><LibraryLabel recipe={recipe} /><AiWrittenBadge recipe={recipe} />
        </div>
        <p>{[recipe.description, meta].filter(Boolean).join(' — ')}</p>
        <div className="tags">{recipe.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>
        <div className="head-actions">
          {recipe.steps.length > 0 && (
            <Link className="cook-btn" to={`/cook/${encodeURIComponent(recipe.library)}/${encodeURIComponent(recipe.id)}`}
              title={COOK_MESSAGES.buttonHint}>
              {COOK_MESSAGES.button}
            </Link>
          )}
          <SaveButton recipe={recipe} onChanged={onRecipeChanged} />
        </div>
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
              {step.timer_minutes ? <StepTimerBadge recipe={recipe} index={index} step={step} /> : null}
            </li>
          ))}
        </ol>

        {recipe.notes && (
          <>
            <h3>Notes</h3>
            <div className="notes-box">{recipe.notes}</div>
          </>
        )}

        <GoesWith recipe={recipe} />
        <RecipeAsk recipe={recipe} />
      </div>
    </>
  )
}
