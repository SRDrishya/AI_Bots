import { Link, NavLink } from 'react-router-dom'

export default function Header() {
  return (
    <header className="topbar">
      <Link to="/" className="brand">
        <div className="brand-mark" aria-hidden="true">🍲</div>
        BhojanaMitra
      </Link>
      <nav>
        <NavLink to="/" end>Find a recipe</NavLink>
        <NavLink to="/recipes">My recipes</NavLink>
      </nav>
    </header>
  )
}
