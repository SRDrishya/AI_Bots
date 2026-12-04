import { useEffect, useRef } from 'react'
import RecipeView from './RecipeView.jsx'

/** A recipe in a pop-up (used for search results).
 *  `have` (optional, from a search): ingredient names you already have; they get a tick.
 *  `onRecipeChanged` gets the updated recipe after it's saved or removed from My recipes. */
export default function RecipeDetail({ recipe, have = null, onClose, onRecipeChanged }) {
  const dialogRef = useRef(null)

  useEffect(() => {
    const dialog = dialogRef.current
    dialog.showModal()
    return () => dialog.close()
  }, [])

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="detailTitle"
      onClose={onClose}
      onClick={(event) => { if (event.target === dialogRef.current) onClose() }}  // backdrop click
    >
      <RecipeView
        recipe={recipe}
        have={have}
        onRecipeChanged={onRecipeChanged}
        titleId="detailTitle"
        headExtra={<button className="close-btn" aria-label="Close" onClick={onClose}>×</button>}
      />
    </dialog>
  )
}
