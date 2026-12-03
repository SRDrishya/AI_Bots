import { LIBRARY_LABELS } from '../messages.js'
import { DIET_LABEL, recipeMeta } from './recipeText.js'
import TimeBadge from './TimeBadge.jsx'

export function DietMark({ diet }) {
  if (!diet) return null
  return <span className={`diet ${diet}`} title={DIET_LABEL[diet]} aria-label={DIET_LABEL[diet]} />
}

/** 🔒 Only you / 🌍 Shared / 🌍 Shared by you */
export function LibraryLabel({ recipe }) {
  const text = recipe.library === 'mine' ? LIBRARY_LABELS.mine
    : recipe.added_by_me ? LIBRARY_LABELS.sharedByMe : LIBRARY_LABELS.shared
  return <span className={`library-label ${recipe.library}`}>{text}</span>
}

/** Recipes are unique by library + id (the same name can be in the shared library and yours). */
export const recipeKey = (recipe) => `${recipe.library}/${recipe.id}`

export default function RecipeCard({ recipe, onOpen }) {
  return (
    <button type="button" className="recipe-card" onClick={onOpen}>
      <h3><DietMark diet={recipe.diet} />{recipe.title}</h3>
      <div className="card-badges"><TimeBadge recipe={recipe} /><LibraryLabel recipe={recipe} /></div>
      <div className="meta">{recipeMeta(recipe)}</div>
      {recipe.description && <div className="meta">{recipe.description}</div>}
      {recipe.tags.length > 0 && <div className="from">{recipe.tags.slice(0, 3).join(' · ')}</div>}
    </button>
  )
}
