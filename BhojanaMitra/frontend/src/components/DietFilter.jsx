import { useEffect, useState } from 'react'
import { DIET_FILTER } from '../messages.js'

const STORAGE_KEY = 'bhojanamitra.diet'
export const DIET_CHOICES = ['any', 'veg', 'non-veg']

/** The person's veg / non-veg choice, remembered in this browser so suggestions keep using it. */
export function useDietPreference() {
  const [diet, setDiet] = useState(() => {
    const stored = localStorage.getItem(STORAGE_KEY)
    return DIET_CHOICES.includes(stored) ? stored : 'any'
  })
  useEffect(() => { localStorage.setItem(STORAGE_KEY, diet) }, [diet])
  return [diet, setDiet]
}

/** Does a recipe pass the filter? Recipes with an unknown diet only show under "All". */
export const matchesDiet = (recipe, diet) => diet === 'any' || recipe.diet_group === diet

/** All / Veg / Non-veg switch. */
export default function DietFilter({ value, onChange }) {
  return (
    <div className="diet-filter" role="radiogroup" aria-label={DIET_FILTER.label}>
      {DIET_CHOICES.map((choice) => (
        <button
          key={choice}
          type="button"
          role="radio"
          aria-checked={value === choice}
          className={`diet-choice ${choice} ${value === choice ? 'active' : ''}`}
          onClick={() => onChange(choice)}
        >
          {choice !== 'any' && <span className={`diet ${choice}`} aria-hidden="true" />}
          {DIET_FILTER[choice]}
        </button>
      ))}
    </div>
  )
}
