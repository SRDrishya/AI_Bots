import { useRef, useState } from 'react'

const QUICK_INGREDIENTS = ['Onion', 'Tomato', 'Rice', 'Potato', 'Paneer', 'Dal', 'Egg', 'Curd']

function tidy(raw) {
  const name = raw.trim().replace(/\s+/g, ' ')
  return name ? name.charAt(0).toUpperCase() + name.slice(1) : ''
}

export default function PantryCard() {
  const [ingredients, setIngredients] = useState([])
  const [draft, setDraft] = useState('')
  const [notice, setNotice] = useState('')
  const inputRef = useRef(null)

  const add = (raw) => {
    const name = tidy(raw)
    if (!name) return ingredients
    const exists = ingredients.some((item) => item.toLowerCase() === name.toLowerCase())
    const next = exists ? ingredients : [...ingredients, name]
    setIngredients(next)
    return next
  }

  const remove = (name) => setIngredients(ingredients.filter((item) => item !== name))

  const onKeyDown = (event) => {
    if (event.key === 'Enter' || event.key === ',') {
      event.preventDefault()
      add(draft)
      setDraft('')
    } else if (event.key === 'Backspace' && !draft && ingredients.length) {
      setIngredients(ingredients.slice(0, -1))
    }
  }

  const findRecipes = () => {
    const list = draft.trim() ? add(draft) : ingredients
    setDraft('')
    setNotice(list.length
      ? `Got it: ${list.join(', ')}. Recipe search over your saved recipes is the next part being built.`
      : 'Add at least one ingredient first.')
  }

  const clear = () => {
    setIngredients([])
    setDraft('')
    setNotice('')
    inputRef.current?.focus()
  }

  return (
    <section className="pantry-card" id="pantry">
      <h2>What ingredients do you have?</h2>
      <p className="hint">Type an ingredient and press Enter or comma. Add as many as you like.</p>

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
          placeholder="e.g. tomato, onion, rice…"
          autoComplete="off"
          aria-label="Add an ingredient"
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

      {notice && <div className="notice" role="status">{notice}</div>}
    </section>
  )
}
