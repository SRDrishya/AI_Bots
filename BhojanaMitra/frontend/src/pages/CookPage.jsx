import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api.js'
import { useSpeech, useVoiceCommands, useWakeLock, voiceSupported } from '../cookTools.js'
import { COOK_MESSAGES, TIMER_MESSAGES } from '../messages.js'
import { formatClock, isRinging, remainingMs, useTimers } from '../timers.jsx'

const SAVE_DELAY = 600
const READ_ALOUD_KEY = 'bhojanamitra.readAloud'
const VOICE_KEY = 'bhojanamitra.voice'

function IngredientLine({ item }) {
  const amount = [item.quantity, item.unit].filter(Boolean).join(' ')
  return (
    <>
      {amount && <span className="qty">{amount} </span>}
      {item.name}
      {item.note && <span className="note">, {item.note}</span>}
      {item.optional && <span className="optional"> ({COOK_MESSAGES.optional})</span>}
      {item.to_taste && <span className="optional"> ({COOK_MESSAGES.toTaste})</span>}
    </>
  )
}

/** The timer for one step: a button to start it, or how long is left. */
function StepTimer({ minutes, label, recipeRef }) {
  const timers = useTimers()
  const timer = timers.timers.find((t) => t.recipe?.library === recipeRef.library && t.recipe?.id === recipeRef.id
    && t.recipe?.step === recipeRef.step)
  if (!minutes) return null
  if (!timer) {
    return (
      <button type="button" className="btn cook-timer-btn" title={TIMER_MESSAGES.startHint}
        onClick={() => timers.start({ label, minutes, recipe: recipeRef })}>
        {TIMER_MESSAGES.start(minutes)}
      </button>
    )
  }
  const ringing = isRinging(timer, timers.now)
  return (
    <div className={`cook-timer-status ${ringing ? 'ringing' : ''}`}>
      {ringing ? TIMER_MESSAGES.done : TIMER_MESSAGES.running(formatClock(remainingMs(timer, timers.now)))}
      {ringing && <button type="button" className="btn btn-primary" onClick={() => timers.stop(timer.id)}>{TIMER_MESSAGES.stopAlarm}</button>}
    </div>
  )
}

/** Cook along: get ready (how many people, gather ingredients), then one step at a time. */
export default function CookPage() {
  const { library, id } = useParams()
  const navigate = useNavigate()
  const timers = useTimers()
  const [recipe, setRecipe] = useState(null)
  const [plan, setPlan] = useState(null)
  const [error, setError] = useState('')
  const [loaded, setLoaded] = useState(false)       // recipe and any saved session are in
  const [people, setPeople] = useState(null)
  const [stage, setStage] = useState('ready')       // ready | steps | done
  const [step, setStep] = useState(0)
  const [checked, setChecked] = useState([])
  const [readAloud, setReadAloud] = useState(() => localStorage.getItem(READ_ALOUD_KEY) === '1')
  const [voiceOn, setVoiceOn] = useState(() => localStorage.getItem(VOICE_KEY) === '1' && voiceSupported())
  const speech = useSpeech()
  const saveTimer = useRef(null)

  // The recipe, and where you were if you were cooking it before.
  useEffect(() => {
    let current = true
    Promise.all([api.recipe(library, id), api.cooking().catch(() => null)])
      .then(([found, session]) => {
        if (!current) return
        setRecipe(found)
        if (session && session.library === library && session.recipe_id === id) {
          setPeople(session.people ?? found.servings)
          setStage(session.stage)
          setStep(session.step)
          setChecked(session.checked)
        } else {
          setPeople(found.servings)
        }
        setLoaded(true)
      })
      .catch(() => { if (current) setError(COOK_MESSAGES.loadFailed) })
    return () => { current = false }
  }, [library, id])

  // Amounts for the chosen number of people.
  useEffect(() => {
    if (!loaded) return
    api.cookPlan(library, id, people).then(setPlan).catch(() => setError(COOK_MESSAGES.loadFailed))
  }, [loaded, library, id, people])

  // Save where you are on your account (so you can carry on later, on any device).
  useEffect(() => {
    if (!loaded || !recipe) return undefined
    clearTimeout(saveTimer.current)
    saveTimer.current = setTimeout(() => {
      api.saveCooking({ library, recipe_id: id, title: recipe.title, people, stage, step, checked }).catch(() => {})
    }, SAVE_DELAY)
    return () => clearTimeout(saveTimer.current)
  }, [loaded, recipe, library, id, people, stage, step, checked])

  useEffect(() => { localStorage.setItem(READ_ALOUD_KEY, readAloud ? '1' : '0') }, [readAloud])
  useEffect(() => { localStorage.setItem(VOICE_KEY, voiceOn ? '1' : '0') }, [voiceOn])
  useWakeLock(Boolean(recipe) && stage !== 'done')

  const steps = plan?.steps ?? []
  const total = steps.length
  const current = steps[Math.min(step, Math.max(0, total - 1))]
  const stepRef = recipe ? { library, id, title: recipe.title, step } : null

  const say = useCallback((index) => {
    const item = steps[index]
    if (item) speech.speak(`${COOK_MESSAGES.stepOf(index + 1, total)}. ${item.text}`)
  }, [steps, total, speech])

  // Read each step aloud as you reach it.
  useEffect(() => {
    if (stage === 'steps' && readAloud && current) say(step)
    if (!readAloud) speech.cancel()
  }, [stage, step, readAloud, Boolean(current)])   // eslint-disable-line react-hooks/exhaustive-deps

  const goNext = useCallback(() => {
    if (stage === 'ready') { setStage('steps'); setStep(0); return }
    if (stage !== 'steps') return
    if (step + 1 < total) setStep(step + 1)
    else { setStage('done'); speech.cancel() }
  }, [stage, step, total, speech])
  const goBack = useCallback(() => {
    if (stage === 'done') { setStage('steps'); setStep(Math.max(0, total - 1)); return }
    if (stage !== 'steps') return
    if (step > 0) setStep(step - 1)
    else setStage('ready')
  }, [stage, step, total])
  const startStepTimer = useCallback(() => {
    if (stage !== 'steps' || !current?.timer_minutes || !stepRef) return
    const already = timers.timers.some((t) => t.recipe?.id === id && t.recipe?.library === library && t.recipe?.step === step)
    if (!already) timers.start({ label: current.text, minutes: current.timer_minutes, recipe: stepRef })
  }, [stage, current, stepRef, timers, id, library, step])

  // Keyboard: arrows move between steps (not while typing somewhere).
  useEffect(() => {
    const onKey = (event) => {
      if (event.target.closest?.('input, textarea')) return
      if (event.key === 'ArrowRight') goNext()
      if (event.key === 'ArrowLeft') goBack()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [goNext, goBack])

  const voice = useVoiceCommands({
    enabled: voiceOn && Boolean(recipe),
    paused: speech.speaking,
    onCommand: (command) => {
      if (command === 'next') goNext()
      else if (command === 'back') goBack()
      else if (command === 'repeat') say(step)
      else if (command === 'timer') startStepTimer()
      else if (command === 'stop') timers.stopRinging()
    },
  })

  const exit = () => { speech.cancel(); navigate(window.history.length > 1 ? -1 : '/') }
  const finish = async () => {
    await api.endCooking().catch(() => {})
    navigate('/')
  }
  const toggleChecked = (index) =>
    setChecked((list) => (list.includes(index) ? list.filter((i) => i !== index) : [...list, index]))

  if (error) return <div className="notice">{error}</div>
  if (!recipe || !plan) return null
  const ingredients = plan.ingredients

  return (
    <section className="cook">
      <header className="cook-head">
        <div>
          <div className="cook-kicker">{COOK_MESSAGES.button}</div>
          <h1>{recipe.title}</h1>
        </div>
        <button type="button" className="btn btn-ghost" onClick={exit} title={COOK_MESSAGES.exitHint}>{COOK_MESSAGES.exit}</button>
      </header>

      {stage === 'ready' && (
        <div className="cook-card">
          <h2>{COOK_MESSAGES.ready}</h2>
          <div className="cook-people">
            <span>{COOK_MESSAGES.howMany}</span>
            {plan.servings ? (
              <div className="stepper">
                <button type="button" aria-label={COOK_MESSAGES.fewer} disabled={people <= 1}
                  onClick={() => setPeople((n) => Math.max(1, n - 1))}>−</button>
                <strong>{COOK_MESSAGES.people(people)}</strong>
                <button type="button" aria-label={COOK_MESSAGES.more} disabled={people >= 50}
                  onClick={() => setPeople((n) => Math.min(50, n + 1))}>+</button>
              </div>
            ) : null}
            <small>{plan.servings ? COOK_MESSAGES.recipeServes(plan.servings) : COOK_MESSAGES.servesUnknown}</small>
          </div>

          <h3>{COOK_MESSAGES.gather}</h3>
          <p className="hint">{COOK_MESSAGES.gatherHint} {COOK_MESSAGES.gathered(checked.length, ingredients.length)}</p>
          <ul className="cook-checklist">
            {ingredients.map((item, index) => (
              <li key={index} className={checked.includes(index) ? 'checked' : ''}>
                <label>
                  <input type="checkbox" checked={checked.includes(index)} onChange={() => toggleChecked(index)} />
                  <span><IngredientLine item={item} /></span>
                </label>
              </li>
            ))}
          </ul>
          <button type="button" className="btn btn-primary cook-big" onClick={goNext}>{COOK_MESSAGES.startCooking}</button>
        </div>
      )}

      {stage === 'steps' && current && (
        <>
          <div className="cook-progress" aria-hidden="true"><span style={{ width: `${((step + 1) / total) * 100}%` }} /></div>
          <div className="cook-card cook-step" aria-live="polite">
            <div className="cook-step-number">{COOK_MESSAGES.stepOf(step + 1, total)}</div>
            <p className="cook-step-text">{current.text}</p>
            {current.ingredients.length > 0 && (
              <div className="cook-step-ingredients">
                <h3>{COOK_MESSAGES.forThisStep}</h3>
                <ul>
                  {current.ingredients.map((index) => <li key={index}><IngredientLine item={ingredients[index]} /></li>)}
                </ul>
              </div>
            )}
            <StepTimer minutes={current.timer_minutes} label={current.text} recipeRef={stepRef} />
          </div>

          <div className="cook-nav">
            <button type="button" className="btn btn-ghost cook-big" onClick={goBack}>{COOK_MESSAGES.back}</button>
            <button type="button" className="btn btn-primary cook-big" onClick={goNext}>
              {step + 1 < total ? COOK_MESSAGES.next : COOK_MESSAGES.finish}
            </button>
          </div>

          <div className="cook-tools">
            {speech.supported && (
              <>
                <button type="button" className={`cook-toggle ${readAloud ? 'on' : ''}`} aria-pressed={readAloud}
                  onClick={() => setReadAloud((on) => !on)}>{COOK_MESSAGES.readAloud}</button>
                <button type="button" className="cook-toggle" onClick={() => say(step)}>{COOK_MESSAGES.repeat}</button>
              </>
            )}
            {voiceSupported() ? (
              <button type="button" className={`cook-toggle ${voiceOn ? 'on' : ''}`} aria-pressed={voiceOn}
                onClick={() => setVoiceOn((on) => !on)}>
                {voiceOn && voice.listening ? COOK_MESSAGES.voiceListening : COOK_MESSAGES.voice}
              </button>
            ) : <small>{COOK_MESSAGES.voiceUnsupported}</small>}
          </div>
          {voiceOn && (
            <p className="cook-hint">
              {voice.blocked ? COOK_MESSAGES.voiceBlocked : `${COOK_MESSAGES.voiceHelp} ${COOK_MESSAGES.voicePrivacy}`}
            </p>
          )}
          <p className="cook-hint">{COOK_MESSAGES.keys}</p>

          <details className="cook-all">
            <summary>{COOK_MESSAGES.allIngredients}</summary>
            <ul>{ingredients.map((item, index) => <li key={index}><IngredientLine item={item} /></li>)}</ul>
          </details>
        </>
      )}

      {stage === 'done' && (
        <div className="cook-card cook-done">
          <h2>{COOK_MESSAGES.doneTitle}</h2>
          <p>{COOK_MESSAGES.doneText(recipe.title)}</p>
          <div className="cook-nav">
            <button type="button" className="btn btn-ghost" onClick={() => { setStage('ready'); setStep(0); setChecked([]) }}>
              {COOK_MESSAGES.againFromStart}
            </button>
            <button type="button" className="btn btn-primary" onClick={finish}>{COOK_MESSAGES.doneHome}</button>
          </div>
        </div>
      )}
    </section>
  )
}
