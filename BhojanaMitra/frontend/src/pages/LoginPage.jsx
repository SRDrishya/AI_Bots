import { useEffect, useRef, useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { GoogleAuthProvider, RecaptchaVerifier, signInWithPhoneNumber, signInWithPopup } from 'firebase/auth'
import { useAuth } from '../auth.jsx'
import { auth } from '../firebase.js'
import { LOGIN_MESSAGES as T, loginError } from '../messages.js'

const COUNTRY_CODES = [
  { code: '+91', label: 'India (+91)' },
  { code: '+1', label: 'USA / Canada (+1)' },
  { code: '+44', label: 'UK (+44)' },
  { code: '+971', label: 'UAE (+971)' },
  { code: '+65', label: 'Singapore (+65)' },
  { code: '+61', label: 'Australia (+61)' },
]

function GoogleButton({ busy, onClick }) {
  return (
    <button type="button" className="btn google-btn" onClick={onClick} disabled={busy}>
      <svg viewBox="0 0 48 48" width="20" height="20" aria-hidden="true">
        <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
        <path fill="#FF3D00" d="M6.3 14.7l6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
        <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-7.9l-6.5 5C9.5 39.6 16.2 44 24 44z" />
        <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
      </svg>
      {T.google}
    </button>
  )
}

export default function LoginPage() {
  const { user, ready } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const goTo = location.state?.from ?? '/'   // the page they wanted before being sent here

  const [country, setCountry] = useState('+91')
  const [number, setNumber] = useState('')
  const [code, setCode] = useState('')
  const [confirmation, setConfirmation] = useState(null)   // set once the SMS has been sent
  const [busy, setBusy] = useState('')                     // '' | 'google' | 'sending' | 'verifying'
  const [error, setError] = useState('')
  const verifier = useRef(null)

  useEffect(() => () => verifier.current?.clear(), [])

  if (!ready) return null
  if (user) return <Navigate to={goTo} replace />

  const phone = `${country}${number.replace(/\D/g, '')}`

  const signInWithGoogle = async () => {
    setError('')
    setBusy('google')
    try {
      await signInWithPopup(auth, new GoogleAuthProvider())
      navigate(goTo, { replace: true })
    } catch (exc) {
      setError(loginError(exc))
    } finally {
      setBusy('')
    }
  }

  const sendCode = async (event) => {
    event.preventDefault()
    setError('')
    if (number.replace(/\D/g, '').length < 6) {
      setError(T.errors['auth/invalid-phone-number'])
      return
    }
    setBusy('sending')
    try {
      // Invisible reCAPTCHA: Firebase checks it's a person before sending an SMS.
      verifier.current?.clear()
      verifier.current = new RecaptchaVerifier(auth, 'recaptcha-box', { size: 'invisible' })
      setConfirmation(await signInWithPhoneNumber(auth, phone, verifier.current))
      setCode('')
    } catch (exc) {
      setError(loginError(exc))
      verifier.current?.clear()
      verifier.current = null
    } finally {
      setBusy('')
    }
  }

  const verifyCode = async (event) => {
    event.preventDefault()
    setError('')
    if (code.length !== 6) {
      setError(T.errors['auth/missing-verification-code'])
      return
    }
    setBusy('verifying')
    try {
      await confirmation.confirm(code)
      navigate(goTo, { replace: true })
    } catch (exc) {
      setError(loginError(exc))
    } finally {
      setBusy('')
    }
  }

  if (!auth) {
    return (
      <section className="login-card">
        <h1>{T.title}</h1>
        <div className="notice">{T.unavailable}</div>
      </section>
    )
  }

  return (
    <section className="login-card">
      <h1>{T.title}</h1>
      <p className="intro">{T.intro}</p>

      <GoogleButton busy={Boolean(busy)} onClick={signInWithGoogle} />
      <div className="divider"><span>{T.or}</span></div>

      {!confirmation ? (
        <form onSubmit={sendCode} className="phone-form">
          <label htmlFor="phone">{T.phoneLabel}</label>
          <div className="phone-row">
            <select value={country} onChange={(event) => setCountry(event.target.value)} aria-label="Country code">
              {COUNTRY_CODES.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
            </select>
            <input
              id="phone"
              type="tel"
              inputMode="numeric"
              autoComplete="tel-national"
              placeholder="98765 43210"
              value={number}
              onChange={(event) => setNumber(event.target.value)}
            />
          </div>
          <button type="submit" className="btn btn-primary" disabled={Boolean(busy)}>
            {busy === 'sending' ? T.sending : T.sendCode}
          </button>
        </form>
      ) : (
        <form onSubmit={verifyCode} className="phone-form">
          <label htmlFor="code">{T.codeLabel(phone)}</label>
          <input
            id="code"
            className="code-input"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            placeholder="••••••"
            value={code}
            onChange={(event) => setCode(event.target.value.replace(/\D/g, '').slice(0, 6))}
            autoFocus
          />
          <button type="submit" className="btn btn-primary" disabled={Boolean(busy)}>
            {busy === 'verifying' ? T.verifying : T.verify}
          </button>
          <div className="phone-links">
            <button type="button" className="btn-link" onClick={() => { setConfirmation(null); setError('') }}>
              {T.changeNumber}
            </button>
            <button type="button" className="btn-link" onClick={sendCode} disabled={Boolean(busy)}>
              {T.resend}
            </button>
          </div>
        </form>
      )}

      {error && <div className="notice login-error" role="alert">{error}</div>}
      <div id="recaptcha-box" />
    </section>
  )
}
