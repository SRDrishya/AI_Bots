import Header from './components/Header.jsx'
import PantryCard from './components/PantryCard.jsx'
import RecipeLibrary from './components/RecipeLibrary.jsx'
import Roadmap from './components/Roadmap.jsx'

export default function App() {
  return (
    <>
      <Header />
      <main>
        <section className="hero">
          <h1>Bhojana<span>Mitra</span></h1>
          <p className="tagline">Your friend in the kitchen</p>
          <p className="intro">
            Tell me what&apos;s in your kitchen and I&apos;ll find recipes you can make with it,
            then stay with you while you cook: step by step, with timers along the way.
          </p>
        </section>
        <PantryCard />
        <RecipeLibrary />
        <Roadmap />
      </main>
      <footer>BhojanaMitra · cooked with care 🌶️</footer>
    </>
  )
}
