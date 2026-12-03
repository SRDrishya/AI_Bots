import { Link, NavLink, useNavigate } from 'react-router-dom'
import { displayName, useAuth } from '../auth.jsx'
import { ACCOUNT_MESSAGES } from '../messages.js'

/** "Priya Kumar" -> "PK"; '' for no name (phone sign-in). */
const initials = (name) => (name ?? '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('')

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
          <NavLink to="/recipes">My recipes</NavLink>
          <span className="account">
            {user.photoURL
              ? <img src={user.photoURL} alt="" className="avatar" referrerPolicy="no-referrer" />
              : <span className="avatar" aria-hidden="true">{initials(user.displayName) || '👤'}</span>}
            <span className="account-name">{displayName(user)}</span>
            <button type="button" className="signout" onClick={handleSignOut}>{ACCOUNT_MESSAGES.signOut}</button>
          </span>
        </nav>
      )}
    </header>
  )
}
