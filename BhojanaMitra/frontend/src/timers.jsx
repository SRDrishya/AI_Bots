import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { api } from './api.js'
import { TIMER_MESSAGES } from './messages.js'

/*
 * Kitchen timers: several at once, kept running while you move between pages, saved on your
 * account (so another device shows them too). A finished timer rings (a beep every second and a
 * notification if the page is in the background) until you stop it.
 *
 * A timer: {id, label, seconds, ends_at (ms, running) | remaining_ms (paused), recipe?}
 */

const TimersContext = createContext(null)
export const useTimers = () => useContext(TimersContext)

const SAVE_DELAY = 400

export const remainingMs = (timer, now) =>
  (timer.ends_at != null ? Math.max(0, timer.ends_at - now) : timer.remaining_ms ?? timer.seconds * 1000)
export const isRinging = (timer, now) => timer.ends_at != null && timer.ends_at <= now

export function formatClock(ms) {
  const total = Math.ceil(ms / 1000)
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const seconds = String(total % 60).padStart(2, '0')
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${seconds}` : `${minutes}:${seconds}`
}

// ---------- the alarm sound (Web Audio: no sound file needed) ----------

let audio = null
/** Browsers only allow sound after a tap: call this from a click (e.g. starting a timer). */
export function primeAlarm() {
  try {
    audio = audio ?? new (window.AudioContext || window.webkitAudioContext)()
    if (audio.state === 'suspended') audio.resume()
  } catch {
    audio = null
  }
}

function beep() {
  if (!audio) return
  const start = audio.currentTime
  for (const offset of [0, 0.25, 0.5]) {
    const tone = audio.createOscillator()
    const volume = audio.createGain()
    tone.frequency.value = 880
    volume.gain.setValueAtTime(0.0001, start + offset)
    volume.gain.exponentialRampToValueAtTime(0.4, start + offset + 0.02)
    volume.gain.exponentialRampToValueAtTime(0.0001, start + offset + 0.18)
    tone.connect(volume).connect(audio.destination)
    tone.start(start + offset)
    tone.stop(start + offset + 0.2)
  }
}

function notify(timer) {
  try {
    if ('Notification' in window && Notification.permission === 'granted' && document.hidden) {
      new Notification(TIMER_MESSAGES.notifyTitle, { body: timer.label, tag: timer.id })
    }
  } catch {
    // notifications aren't available here
  }
  navigator.vibrate?.([300, 150, 300])
}

const newId = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`

export function TimersProvider({ enabled, children }) {
  const [timers, setTimers] = useState([])
  const [now, setNow] = useState(() => Date.now())
  const [error, setError] = useState('')
  const loaded = useRef(false)
  const saveTimer = useRef(null)
  const notified = useRef(new Set())

  // Load (and reload when the page comes back into view: another device may have changed them).
  useEffect(() => {
    if (!enabled) { setTimers([]); loaded.current = false; return undefined }
    const load = () => api.timers().then((list) => { setTimers(list); loaded.current = true }).catch(() => {})
    load()
    const onVisible = () => { if (!document.hidden) load() }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [enabled])

  // Tick every second while any timer is running.
  const running = timers.some((t) => t.ends_at != null)
  useEffect(() => {
    if (!running) return undefined
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(tick)
  }, [running])

  // Ring: beep each second while a timer is finished; notify once per timer.
  const ringing = timers.filter((t) => isRinging(t, now))
  useEffect(() => {
    if (!ringing.length) return
    beep()
    ringing.forEach((timer) => {
      if (!notified.current.has(timer.id)) {
        notified.current.add(timer.id)
        notify(timer)
      }
    })
  }, [now, ringing.length])   // eslint-disable-line react-hooks/exhaustive-deps

  // Every change is saved (the whole list), shortly after the last one.
  const change = useCallback((update) => {
    setTimers((current) => {
      const next = update(current)
      clearTimeout(saveTimer.current)
      saveTimer.current = setTimeout(() => {
        api.saveTimers(next).then(() => setError('')).catch((failure) => {
          setError(failure?.detail?.reason === 'too_many_timers' ? TIMER_MESSAGES.tooMany : TIMER_MESSAGES.saveFailed)
        })
      }, SAVE_DELAY)
      return next
    })
    setNow(Date.now())
  }, [])

  const start = useCallback(({ label, minutes, recipe = null }) => {
    primeAlarm()
    if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission()
    const seconds = Math.max(1, Math.round(minutes * 60))
    const timer = { id: newId(), label, seconds, ends_at: Date.now() + seconds * 1000, remaining_ms: null, recipe }
    change((list) => [...list, timer].slice(-12))
    return timer.id
  }, [change])

  const pause = (id) => change((list) => list.map((t) => (t.id === id && t.ends_at != null
    ? { ...t, remaining_ms: Math.max(0, t.ends_at - Date.now()), ends_at: null } : t)))
  const resume = (id) => { primeAlarm(); change((list) => list.map((t) => (t.id === id && t.ends_at == null
    ? { ...t, ends_at: Date.now() + (t.remaining_ms ?? t.seconds * 1000), remaining_ms: null } : t))) }
  const addMinute = (id) => change((list) => list.map((t) => {
    if (t.id !== id) return t
    notified.current.delete(id)
    if (t.ends_at != null) return { ...t, ends_at: Math.max(t.ends_at, Date.now()) + 60000, seconds: t.seconds + 60 }
    return { ...t, remaining_ms: (t.remaining_ms ?? 0) + 60000, seconds: t.seconds + 60 }
  }))
  const stop = (id) => { notified.current.delete(id); change((list) => list.filter((t) => t.id !== id)) }
  const stopRinging = () => change((list) => list.filter((t) => !isRinging(t, Date.now())))

  const value = { timers, now, error, start, pause, resume, addMinute, stop, stopRinging }
  return <TimersContext.Provider value={value}>{children}</TimersContext.Provider>
}

/** The running timers, in the bottom-left corner of every page. */
export function TimersTray() {
  const timers = useTimers()
  if (!timers?.timers.length) return null
  const { now } = timers
  return (
    <section className="timers-tray" aria-label={TIMER_MESSAGES.title}>
      {timers.timers.map((timer) => {
        const ringingNow = isRinging(timer, now)
        const paused = timer.ends_at == null
        return (
          <div key={timer.id} className={`timer ${ringingNow ? 'ringing' : ''} ${paused ? 'paused' : ''}`} role={ringingNow ? 'alert' : undefined}>
            <div className="timer-top">
              <span className="timer-clock">{ringingNow ? TIMER_MESSAGES.done : formatClock(remainingMs(timer, now))}</span>
              <button type="button" className="timer-x" onClick={() => timers.stop(timer.id)}
                aria-label={`${TIMER_MESSAGES.stop}: ${timer.label}`} title={TIMER_MESSAGES.stop}>×</button>
            </div>
            <div className="timer-label" title={timer.label}>
              {timer.recipe ? `${timer.recipe.title}: ` : ''}{timer.label}
            </div>
            <div className="timer-actions">
              {ringingNow
                ? <button type="button" className="timer-stop" onClick={() => timers.stop(timer.id)}>{TIMER_MESSAGES.stopAlarm}</button>
                : (
                  <button type="button" onClick={() => (paused ? timers.resume(timer.id) : timers.pause(timer.id))}>
                    {paused ? TIMER_MESSAGES.resume : TIMER_MESSAGES.pause}
                  </button>
                )}
              <button type="button" onClick={() => timers.addMinute(timer.id)}>{TIMER_MESSAGES.addMinute}</button>
            </div>
          </div>
        )
      })}
      {timers.error && <div className="timer-error">{timers.error}</div>}
    </section>
  )
}
