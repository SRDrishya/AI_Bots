export const DIET_LABEL = { veg: 'Veg', vegan: 'Vegan', egg: 'Egg', 'non-veg': 'Non-veg' }

export function recipeMeta(recipe) {
  const parts = []
  if (recipe.cuisine) parts.push(recipe.cuisine)
  if (recipe.total_minutes) parts.push(`${recipe.total_minutes} min`)
  if (recipe.servings) parts.push(`serves ${recipe.servings}`)
  parts.push(`${recipe.ingredients.length} ingredients`)
  return parts.join(' · ')
}
