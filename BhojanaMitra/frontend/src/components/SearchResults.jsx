import { Link } from 'react-router-dom'
import { SEARCH_MESSAGES } from '../messages.js'
import { DietBadge, LibraryLabel, recipeKey } from './RecipeCard.jsx'
import { recipeMeta } from './recipeText.js'
import RecipeImage from './RecipeImage.jsx'
import TimeBadge from './TimeBadge.jsx'

function ResultCard({ result, mode, onOpen }) {
  const { recipe, matched, missing, checked, can_make: canMake } = result
  // In a dish search the first matched term is the dish name; the rest are your ingredients.
  const yourIngredients = mode === 'dish' ? matched.slice(1) : matched
  return (
    <button type="button" className={`recipe-card result-card ${canMake ? 'can-make' : ''}`} onClick={onOpen}>
      <RecipeImage recipe={recipe} size="card" />
      <div className="title-line">
        <h3>{recipe.title}</h3>
        <DietBadge recipe={recipe} />
      </div>
      <div className="card-badges"><TimeBadge recipe={recipe} /><LibraryLabel recipe={recipe} /></div>
      <div className="meta">{recipeMeta(recipe)}</div>
      {recipe.description && mode !== 'ingredients' && <div className="meta">{recipe.description}</div>}
      {yourIngredients.length > 0 && <div className="uses">{SEARCH_MESSAGES.uses(yourIngredients)}</div>}
      {checked && (canMake
        ? <div className="have-all">✓ {SEARCH_MESSAGES.canMake}</div>
        : <div className="missing">{SEARCH_MESSAGES.missing(missing)}</div>)}
      {!checked && <div className="open-hint">{SEARCH_MESSAGES.open}</div>}
    </button>
  )
}

/** Results of a search. `state` is idle | searching | done | failed; `outcome` is {mode, results}. */
export default function SearchResults({ state, terms, diet = 'any', outcome, onOpenRecipe }) {
  const results = outcome?.results ?? []
  if (state === 'idle') return null
  if (state === 'searching' && !outcome) return <div className="notice">{SEARCH_MESSAGES.searching}</div>
  if (state === 'failed') return <div className="notice">{SEARCH_MESSAGES.failed}</div>
  if (!results.length) {
    return (
      <div className="notice">
        {SEARCH_MESSAGES.noMatch(terms, diet)} <Link to="/recipes">{SEARCH_MESSAGES.addMore}</Link>
      </div>
    )
  }

  const { mode } = outcome
  return (
    <div className={`search-results mode-${mode}`}>
      <div className="results-heading">{SEARCH_MESSAGES.heading[mode](results.length)}</div>
      <div className="recipe-grid">
        {results.map((result) => (
          <ResultCard
            key={recipeKey(result.recipe)}
            result={result}
            mode={mode}
            onOpen={() => onOpenRecipe(result.recipe, result.checked ? result.have : null)}
          />
        ))}
      </div>
    </div>
  )
}
