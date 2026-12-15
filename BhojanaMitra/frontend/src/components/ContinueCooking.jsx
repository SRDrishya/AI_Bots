import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { COOK_MESSAGES } from '../messages.js'

/** "You were cooking Tomato Rice (step 3). Continue →": an unfinished cook along, from any device. */
export default function ContinueCooking() {
  const [session, setSession] = useState(null)
  useEffect(() => { api.cooking().then(setSession).catch(() => {}) }, [])
  if (!session || session.stage === 'done') return null
  const step = session.stage === 'steps' ? session.step + 1 : null
  const drop = () => { setSession(null); api.endCooking().catch(() => {}) }
  return (
    <div className="continue-cooking">
      <span>{COOK_MESSAGES.continue(session.title, step)}</span>
      <Link className="btn btn-primary"
        to={`/cook/${encodeURIComponent(session.library)}/${encodeURIComponent(session.recipe_id)}`}>
        {COOK_MESSAGES.continueGo}
      </Link>
      <button type="button" className="btn btn-ghost" onClick={drop}>{COOK_MESSAGES.continueDrop}</button>
    </div>
  )
}
