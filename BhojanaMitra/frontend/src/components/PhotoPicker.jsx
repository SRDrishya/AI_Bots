import { useEffect, useState } from 'react'
import { api } from '../api.js'
import { IMAGE_MESSAGES } from '../messages.js'

/**
 * Search openly licensed photos (Openverse) for a recipe and pick the right one. The search starts
 * with the recipe's name; the words can be changed ("thakkali sadam", "south indian tomato rice").
 *   onPicked(recipe): gets the recipe with its new picture
 */
export default function PhotoPicker({ recipe, onPicked, onClose }) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)   // null while searching
  const [error, setError] = useState('')
  const [picking, setPicking] = useState(null)

  const search = async (words = '') => {
    setResults(null)
    setError('')
    try {
      const found = await api.photoSearch(recipe.library, recipe.id, words)
      setQuery(found.query)
      setResults(found.results)
    } catch {
      setResults([])
      setError(IMAGE_MESSAGES.searchFailed)
    }
  }

  useEffect(() => { search() }, [recipe.library, recipe.id])   // eslint-disable-line react-hooks/exhaustive-deps

  const pick = async (photo) => {
    setPicking(photo.id)
    setError('')
    try {
      onPicked(await api.pickPhoto(recipe.library, recipe.id, photo.id))
    } catch (failure) {
      setError(IMAGE_MESSAGES.errors[failure?.detail?.reason] ?? IMAGE_MESSAGES.pickFailed)
    } finally {
      setPicking(null)
    }
  }

  return (
    <div className="photo-picker">
      <form className="photo-search" onSubmit={(event) => { event.preventDefault(); search(query) }}>
        <input type="search" value={query} onChange={(event) => setQuery(event.target.value)}
          aria-label={IMAGE_MESSAGES.searchLabel} placeholder={IMAGE_MESSAGES.searchLabel} />
        <button type="submit" className="btn btn-primary">{IMAGE_MESSAGES.search}</button>
        {onClose && <button type="button" className="btn btn-ghost" onClick={onClose}>{IMAGE_MESSAGES.close}</button>}
      </form>
      <p className="hint">{IMAGE_MESSAGES.pickHint}</p>
      {results === null && <div className="notice">{IMAGE_MESSAGES.searching}</div>}
      {results?.length === 0 && !error && <div className="notice">{IMAGE_MESSAGES.noResults}</div>}
      {error && <div className="notice">{error}</div>}
      {results?.length > 0 && (
        <div className="photo-results">
          {results.map((photo) => (
            <button type="button" key={photo.id} className="photo-result" disabled={Boolean(picking)}
              onClick={() => pick(photo)} title={photo.title}>
              <img src={photo.thumbnail} alt={photo.title} loading="lazy" referrerPolicy="no-referrer" />
              <span className="photo-credit">{picking === photo.id ? IMAGE_MESSAGES.saving : photo.credit.text}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
