import { useCallback, useEffect, useRef, useState } from 'react'

/** Keep the screen on while `active` (phones and tablets would otherwise dim and lock). */
export function useWakeLock(active) {
  useEffect(() => {
    if (!active || !('wakeLock' in navigator)) return undefined
    let lock = null
    let stopped = false
    const request = async () => {
      try {
        lock = await navigator.wakeLock.request('screen')
      } catch {
        lock = null   // e.g. battery saver: not important enough to tell anyone
      }
    }
    // The lock is dropped whenever the page is hidden; take it again when it's back.
    const onVisible = () => { if (!document.hidden && !stopped) request() }
    request()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      stopped = true
      document.removeEventListener('visibilitychange', onVisible)
      lock?.release().catch(() => {})
    }
  }, [active])
}

/** Read text aloud with the browser's own voice (English, an Indian voice when there is one). */
export function useSpeech() {
  const supported = typeof window !== 'undefined' && 'speechSynthesis' in window
  const [speaking, setSpeaking] = useState(false)

  const speak = useCallback((text) => {
    if (!supported || !text) return
    window.speechSynthesis.cancel()
    const utterance = new SpeechSynthesisUtterance(text)
    const voices = window.speechSynthesis.getVoices()
    utterance.voice = voices.find((v) => v.lang === 'en-IN') ?? voices.find((v) => v.lang.startsWith('en')) ?? null
    utterance.lang = utterance.voice?.lang ?? 'en-IN'
    utterance.rate = 0.95
    utterance.onstart = () => setSpeaking(true)
    utterance.onend = () => setSpeaking(false)
    utterance.onerror = () => setSpeaking(false)
    window.speechSynthesis.speak(utterance)
  }, [supported])

  const cancel = useCallback(() => {
    if (supported) window.speechSynthesis.cancel()
    setSpeaking(false)
  }, [supported])

  useEffect(() => cancel, [cancel])   // stop talking when leaving the page
  return { supported, speaking, speak, cancel }
}

// Spoken words -> commands. Checked in this order, on the last thing said.
const COMMANDS = [
  ['stop', /\b(stop|silence|quiet)\b.*\b(alarm|timer|ringing)\b|\bstop (the )?alarm\b|\bstop timer\b/],
  ['timer', /\b(start|set)\b.*\btimer\b|\btimer\b/],
  ['next', /\b(next|forward|done|go on|continue)\b/],
  ['back', /\b(back|previous|go back|before)\b/],
  ['repeat', /\b(repeat|again|say that|read)\b/],
]

export const voiceSupported = () =>
  typeof window !== 'undefined' && Boolean(window.SpeechRecognition || window.webkitSpeechRecognition)

/**
 * Listen for spoken commands while `enabled`: next, back, repeat, start timer, stop alarm.
 * `onCommand(name)` is called for each. `paused` (e.g. while the page is talking) ignores what's
 * heard, so the app doesn't obey its own voice.
 */
export function useVoiceCommands({ enabled, paused, onCommand }) {
  const [listening, setListening] = useState(false)
  const [blocked, setBlocked] = useState(false)   // the person said no to the microphone
  const handler = useRef(onCommand)
  const pausedRef = useRef(paused)
  handler.current = onCommand
  pausedRef.current = paused

  useEffect(() => {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!enabled || !Recognition) return undefined
    const recognition = new Recognition()
    recognition.lang = 'en-IN'
    recognition.continuous = true
    recognition.interimResults = false
    let active = true

    recognition.onresult = (event) => {
      if (pausedRef.current) return
      const heard = event.results[event.results.length - 1][0].transcript.toLowerCase()
      const match = COMMANDS.find(([, pattern]) => pattern.test(heard))
      if (match) handler.current(match[0])
    }
    recognition.onstart = () => setListening(true)
    recognition.onerror = (event) => {
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        active = false
        setBlocked(true)
      }
    }
    // Browsers stop listening after a while of silence: start again while it's switched on.
    recognition.onend = () => {
      setListening(false)
      if (active) setTimeout(() => { try { recognition.start() } catch { /* already started */ } }, 300)
    }
    setBlocked(false)
    try { recognition.start() } catch { /* already started */ }
    return () => {
      active = false
      recognition.onend = null
      recognition.abort()
      setListening(false)
    }
  }, [enabled])

  return { listening, blocked }
}
