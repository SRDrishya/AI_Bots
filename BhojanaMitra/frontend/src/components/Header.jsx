import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, useNavigate } from 'react-router-dom'
import { displayName, useAuth } from '../auth.jsx'
import { api } from '../api.js'
import { ACCOUNT_MESSAGES, REVIEW_MESSAGES } from '../messages.js'
import LiveClock from './LiveClock.jsx'

/** "Priya Kumar" -> "PK"; '' for no name (phone sign-in). */
const initials = (name) => (name ?? '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('')

/** Avatar and name; clicking opens a small menu with who's signed in and Sign out. */
function AccountMenu({ user, onSignOut }) {
  const [open, setOpen] = useState(false)
  const [isAdmin, setIsAdmin] = useState(false)

  useEffect(() => {
    api.me().then((me) => setIsAdmin(Boolean(me?.is_admin))).catch(() => setIsAdmin(false))
  }, [user.uid])
  const boxRef = useRef(null)

  useEffect(() => {
    if (!open) return undefined
    const closeOnOutside = (event) => { if (!boxRef.current?.contains(event.target)) setOpen(false) }
    const closeOnEscape = (event) => { if (event.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', closeOnOutside)
    document.addEventListener('keydown', closeOnEscape)
    return () => {
      document.removeEventListener('mousedown', closeOnOutside)
      document.removeEventListener('keydown', closeOnEscape)
    }
  }, [open])

  const contact = user.email || user.phoneNumber
  return (
    <div className="account" ref={boxRef}>
      <button
        type="button"
        className="account-btn"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {user.photoURL
          ? <img src={user.photoURL} alt="" className="avatar" referrerPolicy="no-referrer" />
          : <span className="avatar" aria-hidden="true">{initials(user.displayName) || '👤'}</span>}
        <span className="account-name">{displayName(user)}</span>
        <span className="caret" aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="account-menu" role="menu">
          <div className="account-who">
            <strong>{displayName(user)}</strong>
            {contact && contact !== displayName(user) && <span>{contact}</span>}
          </div>
          <NavLink to="/recipes" role="menuitem" className="menu-link" onClick={() => setOpen(false)}>
            📖 {ACCOUNT_MESSAGES.myRecipes}
          </NavLink>
          {isAdmin && (
            <NavLink to="/review" role="menuitem" className="menu-link" onClick={() => setOpen(false)}>
              🛠 {REVIEW_MESSAGES.menu}
            </NavLink>
          )}
          <button type="button" role="menuitem" className="signout" onClick={onSignOut}>
            {ACCOUNT_MESSAGES.signOut}
          </button>
        </div>
      )}
    </div>
  )
}

export default function Header() {
  const { user, signOut } = useAuth()
  const navigate = useNavigate()

  const handleSignOut = async () => {
    await signOut()
    navigate('/login', { replace: true })
  }

  return (
    <header className="topbar">
      <Link to="/" className="brand">
        <div className="brand-mark" aria-hidden="true">🍲</div>
        BhojanaMitra
      </Link>
      {user && (
        <nav>
          <NavLink to="/" end>Find a recipe</NavLink>
          <NavLink to="/browse">Browse recipes</NavLink>
          <div className="account-area">
            <LiveClock />
            <AccountMenu user={user} onSignOut={handleSignOut} />
          </div>
        </nav>
      )}
    </header>
  )
}
