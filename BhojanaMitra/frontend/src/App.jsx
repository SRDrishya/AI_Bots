import { useCallback, useEffect, useState } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { useAuth } from './auth.jsx'
import { ChatBotProvider } from './components/ChatBot.jsx'
import { TimersProvider, TimersTray } from './timers.jsx'
import { RecipeOpenerContext } from './recipeOpener.js'
import Header from './components/Header.jsx'
import RecipeDetail from './components/RecipeDetail.jsx'
import BrowsePage from './pages/BrowsePage.jsx'
import CookPage from './pages/CookPage.jsx'
import HomePage from './pages/HomePage.jsx'
import LoginPage from './pages/LoginPage.jsx'
import RecipesPage from './pages/RecipesPage.jsx'
import ReviewPage from './pages/ReviewPage.jsx'

const PAGE_TITLES = {
  '/': 'BhojanaMitra · your friend in the kitchen',
  '/recipes': 'My recipes · BhojanaMitra',
  '/browse': 'Browse recipes · BhojanaMitra',
  '/review': 'Review questions · BhojanaMitra',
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
  const closeRecipe = useCallback(() => setOpen(null), [])
  // Bumped when a recipe is saved to / removed from My recipes, so that page reloads its list.
  const [recipeChanges, setRecipeChanges] = useState(0)
  const recipeChanged = (recipe) => {
    setOpen((current) => (current ? { ...current, recipe } : current))
    setRecipeChanges((n) => n + 1)
  }
  const { pathname } = useLocation()
  const { user } = useAuth()

  useEffect(() => {
    window.scrollTo(0, 0)
    document.title = PAGE_TITLES[pathname] ?? (pathname.startsWith('/cook/') ? 'Cook along · BhojanaMitra' : PAGE_TITLES['/'])
    setOpen(null)
  }, [pathname])

  return (
    <RecipeOpenerContext.Provider value={openRecipe}>
    <TimersProvider enabled={Boolean(user)}>
    <ChatBotProvider enabled={Boolean(user)} onBeforeAsk={closeRecipe} onOpenRecipe={openRecipe}>
      <Header />
      <main>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/" element={<RequireSignIn><HomePage onOpenRecipe={openRecipe} /></RequireSignIn>} />
          <Route path="/browse" element={<RequireSignIn><BrowsePage changes={recipeChanges} /></RequireSignIn>} />
          <Route path="/cook/:library/:id" element={<RequireSignIn><CookPage /></RequireSignIn>} />
          <Route path="/review" element={<RequireSignIn><ReviewPage /></RequireSignIn>} />
          <Route path="/recipes" element={<RequireSignIn><RecipesPage changes={recipeChanges} /></RequireSignIn>} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <footer>BhojanaMitra · cooked with care 🌶️</footer>

      {open && (
        <RecipeDetail
          recipe={open.recipe}
          have={open.have}
          onClose={() => setOpen(null)}
          onRecipeChanged={recipeChanged}
        />
      )}
      {user && <TimersTray />}
    </ChatBotProvider>
    </TimersProvider>
    </RecipeOpenerContext.Provider>
  )
}
