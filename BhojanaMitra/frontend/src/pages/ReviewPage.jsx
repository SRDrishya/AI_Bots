import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import { IMAGE_MESSAGES, REVIEW_MESSAGES, reviewError } from '../messages.js'
import { useOpenRecipe } from '../recipeOpener.js'
import PhotoPicker from '../components/PhotoPicker.jsx'

/** One new question: edit the wording and answer, then approve or reject. */
function PendingItem({ item, onDone }) {
  const [question, setQuestion] = useState(item.question)
  const [answer, setAnswer] = useState(item.answer ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const act = async (action) => {
    setBusy(true)
    setError('')
    try {
      await action()
      onDone()
    } catch (failure) {
      setError(reviewError(failure))
      setBusy(false)
    }
  }

  return (
    <article className="review-item">
      <div className="review-meta">
        <span className="review-about">
          {item.recipe_title ? REVIEW_MESSAGES.about(item.recipe_title) : REVIEW_MESSAGES.general}
        </span>
        <span>{REVIEW_MESSAGES.asked(item.asked)}</span>
        <span>{REVIEW_MESSAGES.votes(item.helpful, item.not_helpful)}</span>
      </div>
      {item.asked_as !== item.question && <p className="review-asked">{REVIEW_MESSAGES.askedAs(item.asked_as)}</p>}
      <label>
        {REVIEW_MESSAGES.question}
        <input value={question} onChange={(event) => setQuestion(event.target.value)} disabled={busy} />
      </label>
      <label>
        {REVIEW_MESSAGES.answer}
        <textarea rows={4} value={answer} onChange={(event) => setAnswer(event.target.value)} disabled={busy}
          placeholder={REVIEW_MESSAGES.noAnswer} />
      </label>
      {error && <div className="notice">{error}</div>}
      <div className="review-actions">
        <button type="button" className="btn btn-primary" disabled={busy || !question.trim() || !answer.trim()}
          onClick={() => act(() => api.approveQuestion(item.id, question, answer))}>
          {REVIEW_MESSAGES.approve}
        </button>
        <button type="button" className="btn btn-ghost" disabled={busy}
          onClick={() => act(() => api.rejectQuestion(item.id))}>
          {REVIEW_MESSAGES.reject}
        </button>
      </div>
    </article>
  )
}

/** Admins: new questions people asked, waiting to join the shared answers; and approved ones. */
export default function ReviewPage() {
  const [tab, setTab] = useState('pending')
  const [pending, setPending] = useState([])
  const [approved, setApproved] = useState([])
  const [aiRecipes, setAiRecipes] = useState([])
  const [needPhotos, setNeedPhotos] = useState([])
  const [pickingFor, setPickingFor] = useState(null)
  const openRecipe = useOpenRecipe()
  const [state, setState] = useState('loading')   // loading | ready | not_admin | failed

  const load = useCallback(async () => {
    try {
      const [waiting, done, written, photos] = await Promise.all([
        api.reviewList(), api.learnedList(), api.aiRecipes(), api.photosNeeded()])
      setNeedPhotos(photos)
      setPending(waiting)
      setApproved(done)
      setAiRecipes(written)
      setState('ready')
    } catch (failure) {
      setState(failure?.detail?.reason === 'not_admin' ? 'not_admin' : 'failed')
    }
  }, [])

  useEffect(() => { load() }, [load])

  const remove = async (id) => {
    if (!window.confirm(REVIEW_MESSAGES.confirmRemove)) return
    try { await api.removeLearned(id) } catch { /* already gone */ }
    load()
  }

  const removeRecipe = async (recipe) => {
    if (!window.confirm(REVIEW_MESSAGES.confirmRemoveRecipe(recipe.title))) return
    try { await api.removeAiRecipe(recipe.id) } catch { /* already gone */ }
    load()
  }
  const showRecipe = async (id) => {
    try { openRecipe(await api.recipe('shared', id)) } catch { /* removed since */ }
  }
  const shortDate = (iso) => new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })

  return (
    <>
      <section className="page-head">
        <h1>{REVIEW_MESSAGES.title}</h1>
        <p className="intro">{REVIEW_MESSAGES.intro}</p>
      </section>
      {state === 'not_admin' && <div className="notice">{REVIEW_MESSAGES.notAdmin}</div>}
      {state === 'failed' && <div className="notice">{REVIEW_MESSAGES.loadFailed}</div>}
      {state === 'ready' && (
        <section className="review">
          <div className="filter-tabs" role="tablist">
            {[['pending', pending.length], ['approved', approved.length], ['aiRecipes', aiRecipes.length], ['photos', needPhotos.length]].map(([name, count]) => (
              <button key={name} type="button" role="tab" aria-selected={tab === name}
                className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>
                {REVIEW_MESSAGES[name]} <span className="count">{count}</span>
              </button>
            ))}
          </div>
          {tab === 'pending' && (pending.length
            ? pending.map((item) => <PendingItem key={item.id} item={item} onDone={load} />)
            : <div className="empty">{REVIEW_MESSAGES.nothingPending}</div>)}
          {tab === 'approved' && (approved.length
            ? approved.map((item) => (
              <article className="review-item" key={item.id}>
                <div className="review-meta">
                  <span className="review-about">
                    {item.recipe_title ? REVIEW_MESSAGES.about(item.recipe_title) : REVIEW_MESSAGES.general}
                  </span>
                </div>
                <h3>{item.question}</h3>
                <p className="review-answer">{item.answer}</p>
                <div className="review-actions">
                  <button type="button" className="btn btn-ghost" onClick={() => remove(item.id)}>
                    {REVIEW_MESSAGES.remove}
                  </button>
                </div>
              </article>
            ))
            : <div className="empty">{REVIEW_MESSAGES.nothingApproved}</div>)}
          {tab === 'photos' && (
            <>
              <p className="hint">{REVIEW_MESSAGES.photosIntro}</p>
              {needPhotos.length ? needPhotos.map((recipe) => (
                <article className="review-item" key={recipe.id}>
                  <h3>
                    <button type="button" className="link-btn" onClick={() => showRecipe(recipe.id)}>{recipe.title}</button>
                  </h3>
                  {pickingFor === recipe.id ? (
                    <PhotoPicker recipe={recipe} onClose={() => setPickingFor(null)}
                      onPicked={() => { setPickingFor(null); load() }} />
                  ) : (
                    <div className="review-actions">
                      <button type="button" className="btn btn-primary" onClick={() => setPickingFor(recipe.id)}>
                        {IMAGE_MESSAGES.find}
                      </button>
                    </div>
                  )}
                </article>
              )) : <div className="empty">{REVIEW_MESSAGES.nothingPhotos}</div>}
            </>
          )}
          {tab === 'aiRecipes' && (
            <>
              <p className="hint">{REVIEW_MESSAGES.aiIntro}</p>
              {aiRecipes.length ? aiRecipes.map((recipe) => (
                <article className="review-item" key={recipe.id}>
                  <div className="review-meta"><span>{REVIEW_MESSAGES.written(shortDate(recipe.written_at))}</span></div>
                  <h3>
                    <button type="button" className="link-btn" onClick={() => showRecipe(recipe.id)}>{recipe.title}</button>
                  </h3>
                  {recipe.description && <p className="review-answer">{recipe.description}</p>}
                  <div className="review-actions">
                    <button type="button" className="btn btn-ghost" onClick={() => removeRecipe(recipe)}>
                      {REVIEW_MESSAGES.remove}
                    </button>
                  </div>
                </article>
              )) : <div className="empty">{REVIEW_MESSAGES.nothingAi}</div>}
            </>
          )}
        </section>
      )}
    </>
  )
}
