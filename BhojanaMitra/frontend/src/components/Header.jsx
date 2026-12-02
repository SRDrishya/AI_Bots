export default function Header() {
  return (
    <header className="topbar">
      <div className="brand">
        <div className="brand-mark" aria-hidden="true">🍲</div>
        BhojanaMitra
      </div>
      <nav>
        <a href="#pantry">Find a recipe</a>
        <a href="#library">My recipes</a>
        <a href="#coming">What&apos;s cooking</a>
      </nav>
    </header>
  )
}
