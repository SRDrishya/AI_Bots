import { GOES_WITH_MESSAGES, LIBRARY_LABELS } from '../messages.js'
import { DIET_LABEL } from './recipeText.js'

/** The veg / non-veg flag: the usual green square (veg) or red-brown square (non-veg), with a word.
 *  The word says the exact diet (Veg, Vegan, Egg, Non-veg); the colour says which group. */
export function DietBadge({ recipe }) {
  if (!recipe.diet_group) return null
  return (
    <span className={`diet-badge ${recipe.diet_group}`}>
      <span className={`diet ${recipe.diet_group}`} aria-hidden="true" />
      {DIET_LABEL[recipe.diet] ?? DIET_LABEL[recipe.diet_group]}
    </span>
  )
}

/** 🔒 Only you / 🌍 Shared by you / ⭐ Saved / 🌍 Shared */
export function LibraryLabel({ recipe }) {
  const text = recipe.library === 'mine' ? LIBRARY_LABELS.mine
    : recipe.added_by_me ? LIBRARY_LABELS.sharedByMe
      : recipe.saved ? LIBRARY_LABELS.saved : LIBRARY_LABELS.shared
  return <span className={`library-label ${recipe.library} ${recipe.saved ? 'saved' : ''}`}>{text}</span>
}

/** ✨ AI-written: recipes the AI wrote for side dishes. */
export function AiWrittenBadge({ recipe }) {
  if (!recipe.ai_written) return null
  return <span className="ai-badge" title={GOES_WITH_MESSAGES.aiWrittenHint}>{GOES_WITH_MESSAGES.aiWritten}</span>
}

/** Recipes are unique by library + id (the same name can be in the shared library and yours). */
export const recipeKey = (recipe) => `${recipe.library}/${recipe.id}`
