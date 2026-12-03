import { DIET_LABEL, recipeMeta } from './recipeText.js'
import TimeBadge from './TimeBadge.jsx'

export function DietMark({ diet }) {
  if (!diet) return null
  return <span className={`diet ${diet}`} title={DIET_LABEL[diet]} aria-label={DIET_LABEL[diet]} />
}

export default function RecipeCard({ recipe, onOpen }) {
  return (
    <button type="button" className="recipe-card" onClick={onOpen}>
      <h3><DietMark diet={recipe.diet} />{recipe.title}</h3>
      <TimeBadge recipe={recipe} />
      <div className="meta">{recipeMeta(recipe)}</div>
      {recipe.description && <div className="meta">{recipe.description}</div>}
      {recipe.tags.length > 0 && <div className="from">{recipe.tags.slice(0, 3).join(' · ')}</div>}
    </button>
  )
}
