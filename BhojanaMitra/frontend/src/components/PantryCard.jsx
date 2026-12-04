import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { SEARCH_MESSAGES } from '../messages.js'
import DietFilter, { useDietPreference } from './DietFilter.jsx'
import SearchResults from './SearchResults.jsx'

const QUICK_INGREDIENTS = ['Onion', 'Tomato', 'Rice', 'Potato', 'Paneer', 'Dal', 'Egg', 'Curd']

function tidy(raw) {
  const name = raw.trim().replace(/\s+/g, ' ')
  return name ? name.charAt(0).toUpperCase() + name.slice(1) : ''
}

export default function PantryCard({ onOpenRecipe }) {
  const [ingredients, setIngredients] = useState([])
  const [draft, setDraft] = useState('')
  const [hint, setHint] = useState('')
  const [searchState, setSearchState] = useState('idle')   // idle | searching | done | failed
  const [outcome, setOutcome] = useState(null)   // {mode, results} from the last search
  const [diet, setDiet] = useDietPreference()     // any | veg | non-veg: only suggest those
  const inputRef = useRef(null)
  const latestSearch = useRef(0)

  const add = (raw) => {
    const name = tidy(raw)
    if (!name) return ingredients
    const exists = ingredients.some((item) => item.toLowerCase() === name.toLowerCase())
    const next = exists ? ingredients : [...ingredients, name]
    setIngredients(next)
    setHint('')
    return next
  }

  const remove = (name) => setIngredients(ingredients.filter((item) => item !== name))

  const runSearch = async (terms) => {
    const searchId = ++latestSearch.current   // ignore answers to older searches
    setSearchState('searching')
    try {
      const found = await api.search(terms, diet)
      if (searchId !== latestSearch.current) return
      setOutcome(found)
      setSearchState('done')
    } catch {
      if (searchId === latestSearch.current) setSearchState('failed')
    }
  }

  // After the first search, keep results in step with the ingredient list and the veg / non-veg choice.
  useEffect(() => {
    if (searchState === 'idle') return
    if (ingredients.length) runSearch(ingredients)
    else { setOutcome(null); setSearchState('idle') }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ingredients, diet])

  const onKeyDown = (event) => {
    if (event.key === 'Enter' || event.key === ',') {
      event.preventDefault()
      if (event.key === 'Enter' && !draft.trim() && ingredients.length) {
        runSearch(ingredients)   // Enter on an empty box searches
        return
      }
      add(draft)
      setDraft('')
    } else if (event.key === 'Backspace' && !draft && ingredients.length) {
      setIngredients(ingredients.slice(0, -1))
    }
  }

  const findRecipes = () => {
    const list = draft.trim() ? add(draft) : ingredients
    setDraft('')
    if (!list.length) {
      setHint(SEARCH_MESSAGES.needTerm)
      return
    }
    runSearch(list)
  }

  const clear = () => {
    setIngredients([])
    setDraft('')
    setHint('')
    setOutcome(null)
    setSearchState('idle')
    inputRef.current?.focus()
  }

  return (
    <section className="pantry-card" id="pantry">
      <div className="pantry-head">
        <h2>What would you like to cook?</h2>
        <DietFilter value={diet} onChange={setDiet} />
      </div>
      <p className="hint">
        Type a dish (like <em>tomato rice</em>) or the ingredients you have. Press Enter or comma after each one.
      </p>

      <div className="chip-input" onClick={() => inputRef.current?.focus()}>
        {ingredients.map((name) => (
          <span className="chip" key={name}>
            {name}
            <button type="button" aria-label={`Remove ${name}`} onClick={() => remove(name)}>×</button>
          </span>
        ))}
        <input
          ref={inputRef}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder="e.g. tomato rice, or tomato, onion…"
          autoComplete="off"
          aria-label="Add a dish or an ingredient"
        />
      </div>

      <div className="quick-add">
        <small>Quick add:</small>
        {QUICK_INGREDIENTS.map((name) => (
          <button type="button" key={name} onClick={() => add(name)}>+ {name}</button>
        ))}
      </div>

      <div className="actions">
        <button className="btn btn-primary" onClick={findRecipes}>Find recipes</button>
        <button className="btn btn-ghost" onClick={clear}>Clear</button>
      </div>

      {hint && <div className="notice" role="status">{hint}</div>}
      <div aria-live="polite">
        <SearchResults state={searchState} terms={ingredients} diet={diet} outcome={outcome} onOpenRecipe={onOpenRecipe} />
      </div>
    </section>
  )
}
