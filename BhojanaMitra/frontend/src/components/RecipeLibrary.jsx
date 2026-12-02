import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import RecipeCard from './RecipeCard.jsx'
import RecipeDetail from './RecipeDetail.jsx'
import { timeAgo } from './recipeText.js'

const POLL_MS = 5000
const STATUS_LABEL = {
  converted: 'Converted', failed: 'Failed', no_recipe: 'No recipe',
  unsupported: 'Not supported', waiting: 'Waiting for AI',
}

function StatusLine({ status, error }) {
  if (error) return <div className="status-line warn">{error}</div>
  if (!status) return <div className="status-line">Loading…</div>
  if (!status.ai_ready) {
    return <div className="status-line warn">AI isn&apos;t set up, so new files can&apos;t be read. {status.ai_hint}</div>
  }
  if (status.working_on) return <div className="status-line busy">Reading {status.working_on}…</div>
  return <div className="status-line">Watching the folder. Last checked {timeAgo(status.last_scan)}.</div>
}

function FileList({ files }) {
  const failed = files.filter((f) => f.status === 'failed').length
  return (
    <details className="files" open={failed > 0 || undefined}>
      <summary>Files ({files.length}){failed ? ` · ${failed} failed` : ''}</summary>
      {files.map((file) => (
        <div className="file-row" key={file.file}>
          <span className="name">{file.file}</span>
          <span className={`pill ${file.status}`}>{STATUS_LABEL[file.status] ?? file.status}</span>
          {file.recipe_ids.length > 0 && <span className="meta">{file.recipe_ids.length} recipe(s)</span>}
          {file.error && file.status !== 'converted' && <span className="error">{file.error}</span>}
        </div>
      ))}
    </details>
  )
}

export default function RecipeLibrary() {
  const [status, setStatus] = useState(null)
  const [recipes, setRecipes] = useState([])
  const [error, setError] = useState('')
  const [scanning, setScanning] = useState(false)
  const [openRecipe, setOpenRecipe] = useState(null)

  const refresh = useCallback(async () => {
    try {
      const [nextStatus, nextRecipes] = await Promise.all([api.library(), api.recipes()])
      setStatus(nextStatus)
      setRecipes(nextRecipes)
      setError('')
    } catch {
      setError("Couldn't reach the app. Is the backend running?")
    }
  }, [])

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, POLL_MS)
    return () => clearInterval(timer)
  }, [refresh])

  const scanNow = async () => {
    setScanning(true)
    const poll = setInterval(refresh, 1500)   // show "Reading <file>…" while it works
    try {
      await api.scanNow()
    } catch (exc) {
      setError(exc.message)
    } finally {
      clearInterval(poll)
      setScanning(false)
      refresh()
    }
  }

  return (
    <>
      <h2 className="section-title" id="library">My recipes</h2>
      <section>
        <div className="library-bar">
          <div>
            <div className="folder">
              Drop recipe files (text, PDF or photos) into <code>{status?.folder ?? 'recipes'}</code>
            </div>
            <StatusLine status={status} error={error} />
          </div>
          <button className="btn btn-primary" onClick={scanNow} disabled={scanning}>
            {scanning ? 'Checking…' : 'Check folder now'}
          </button>
        </div>

        {status && <FileList files={status.files} />}

        <div className="recipe-grid">
          {recipes.length === 0 ? (
            <div className="empty">
              No recipes yet. Drop a recipe file into the folder above and it will show up here in a moment.
            </div>
          ) : (
            recipes.map((recipe) => (
              <RecipeCard key={recipe.id} recipe={recipe} onOpen={() => setOpenRecipe(recipe)} />
            ))
          )}
        </div>
      </section>

      {openRecipe && <RecipeDetail recipe={openRecipe} onClose={() => setOpenRecipe(null)} />}
    </>
  )
}
