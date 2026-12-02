import { DIET_LABEL, recipeMeta } from './recipeText.js'

export function DietMark({ diet }) {
  if (!diet) return null
  return <span className={`diet ${diet}`} title={DIET_LABEL[diet]} aria-label={DIET_LABEL[diet]} />
}

export default function RecipeCard({ recipe, onOpen }) {
  return (
    <button type="button" className="recipe-card" onClick={onOpen}>
      <h3><DietMark diet={recipe.diet} />{recipe.title}</h3>
      <div className="meta">{recipeMeta(recipe)}</div>
      {recipe.description && <div className="meta">{recipe.description}</div>}
      <div className="from">from {recipe.source_file}</div>
    </button>
  )
}
