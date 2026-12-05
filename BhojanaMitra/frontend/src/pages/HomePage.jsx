import { Link } from 'react-router-dom'
import { useChatBot } from '../components/ChatBot.jsx'
import ContinueCooking from '../components/ContinueCooking.jsx'
import PantryCard from '../components/PantryCard.jsx'
import Roadmap from '../components/Roadmap.jsx'

export default function HomePage({ onOpenRecipe }) {
  const { openChat } = useChatBot()
  return (
    <>
      <section className="hero">
        <h1>Bhojana<span>Mitra</span></h1>
        <p className="tagline">Your friend in the kitchen</p>
        <p className="intro">
          Tell me what&apos;s in your kitchen and I&apos;ll find recipes you can make with it,
          then stay with you while you cook: step by step, with timers along the way.
        </p>
      </section>
      <ContinueCooking />
      <PantryCard onOpenRecipe={onOpenRecipe} />
      <p className="page-link">
        Want to look through everything? <Link to="/browse">Browse all recipes →</Link>
        {' · '}Your uploads and saved ones are in <Link to="/recipes">My recipes</Link>.
        <br />
        Have a cooking question?{' '}
        <button type="button" className="link-btn" onClick={openChat}>Ask BhojanaMitra 💬</button>
      </p>
      <Roadmap />
    </>
  )
}
