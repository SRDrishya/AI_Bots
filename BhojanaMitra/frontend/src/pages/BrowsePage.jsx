import RecipeLibrary from '../components/RecipeLibrary.jsx'
import { BROWSE_MESSAGES } from '../messages.js'

export default function BrowsePage({ changes }) {
  return (
    <>
      <section className="page-head">
        <h1>{BROWSE_MESSAGES.title}</h1>
        <p className="intro">{BROWSE_MESSAGES.intro}</p>
      </section>
      <RecipeLibrary scope="all" changes={changes} />
    </>
  )
}
