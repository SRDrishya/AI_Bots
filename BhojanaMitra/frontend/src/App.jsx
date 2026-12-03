import { useEffect, useState } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import Header from './components/Header.jsx'
import RecipeDetail from './components/RecipeDetail.jsx'
import HomePage from './pages/HomePage.jsx'
import RecipesPage from './pages/RecipesPage.jsx'

const PAGE_TITLES = {
  '/': 'BhojanaMitra · your friend in the kitchen',
  '/recipes': 'My recipes · BhojanaMitra',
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
          <Route path="/" element={<HomePage onOpenRecipe={openRecipe} />} />
          <Route path="/recipes" element={<RecipesPage onOpenRecipe={openRecipe} />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <footer>BhojanaMitra · cooked with care 🌶️</footer>

      {open && <RecipeDetail recipe={open.recipe} have={open.have} onClose={() => setOpen(null)} />}
    </>
  )
}
