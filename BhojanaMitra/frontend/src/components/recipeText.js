export const DIET_LABEL = { veg: 'Veg', vegan: 'Vegan', egg: 'Egg', 'non-veg': 'Non-veg' }

export function recipeMeta(recipe) {
  const parts = []
  if (recipe.cuisine) parts.push(recipe.cuisine)
  if (recipe.total_minutes) parts.push(`${recipe.total_minutes} min`)
  if (recipe.servings) parts.push(`serves ${recipe.servings}`)
  parts.push(`${recipe.ingredients.length} ingredients`)
  return parts.join(' · ')
}

export function timeAgo(iso) {
  if (!iso) return 'not yet'
  const seconds = Math.round((Date.now() - new Date(iso)) / 1000)
  if (seconds < 60) return 'just now'
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`
  return new Date(iso).toLocaleString()
}
