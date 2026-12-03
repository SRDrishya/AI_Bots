import { useEffect, useState } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { useAuth } from './auth.jsx'
import Header from './components/Header.jsx'
import RecipeDetail from './components/RecipeDetail.jsx'
import HomePage from './pages/HomePage.jsx'
import LoginPage from './pages/LoginPage.jsx'
import RecipesPage from './pages/RecipesPage.jsx'

const PAGE_TITLES = {
  '/': 'BhojanaMitra · your friend in the kitchen',
  '/recipes': 'My recipes · BhojanaMitra',
  '/login': 'Sign in · BhojanaMitra',
}

/** Pages that need sign-in: anyone signed out goes to /login, then comes back here. */
function RequireSignIn({ children }) {
  const { user, ready } = useAuth()
  const location = useLocation()
  if (!ready) return null   // Firebase is still restoring the session
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  return children
}

export default function App() {
  // The open recipe pop-up, shared by every page.
  // `have` (from a search) ticks the ingredients you already have.
  const [open, setOpen] = useState(null)
  const openRecipe = (recipe, have = null) => setOpen({ recipe, have })
  const { pathname } = useLocation()

  useEffect(() => {
    window.scrollTo(0, 0)
    document.title = PAGE_TITLES[pathname] ?? PAGE_TITLES['/']
    setOpen(null)
  }, [pathname])

  return (
    <>
      <Header />
      <main>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/" element={<RequireSignIn><HomePage onOpenRecipe={openRecipe} /></RequireSignIn>} />
          <Route path="/recipes" element={<RequireSignIn><RecipesPage onOpenRecipe={openRecipe} /></RequireSignIn>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <footer>BhojanaMitra · cooked with care 🌶️</footer>

      {open && <RecipeDetail recipe={open.recipe} have={open.have} onClose={() => setOpen(null)} />}
    </>
  )
}
