import { Link } from 'react-router-dom'
import LiveClock from '../components/LiveClock.jsx'
import PantryCard from '../components/PantryCard.jsx'
import Roadmap from '../components/Roadmap.jsx'

export default function HomePage({ onOpenRecipe }) {
  return (
    <>
      <section className="hero">
        <h1>Bhojana<span>Mitra</span></h1>
        <p className="tagline">Your friend in the kitchen</p>
        <LiveClock />
        <p className="intro">
          Tell me what&apos;s in your kitchen and I&apos;ll find recipes you can make with it,
          then stay with you while you cook: step by step, with timers along the way.
        </p>
      </section>
      <PantryCard onOpenRecipe={onOpenRecipe} />
      <p className="page-link">
        Want to add your own recipes or browse them all? <Link to="/recipes">Go to My recipes →</Link>
      </p>
      <Roadmap />
    </>
  )
}
