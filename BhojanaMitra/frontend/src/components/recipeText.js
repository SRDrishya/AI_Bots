export const DIET_LABEL = { veg: 'Veg', vegan: 'Vegan', egg: 'Egg', 'non-veg': 'Non-veg' }

/** Small details line under a recipe title. The time has its own badge (TimeBadge). */
export function recipeMeta(recipe) {
  const parts = []
  if (recipe.cuisine) parts.push(recipe.cuisine)
  if (recipe.servings) parts.push(`serves ${recipe.servings}`)
  parts.push(`${recipe.ingredients.length} ingredients`)
  return parts.join(' · ')
}
