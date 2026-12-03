import RecipeLibrary from '../components/RecipeLibrary.jsx'

export default function RecipesPage({ onOpenRecipe }) {
  return (
    <>
      <section className="page-head">
        <h1>My recipes</h1>
        <p className="intro">Every recipe you&apos;ve added. Upload more and they&apos;ll appear here.</p>
      </section>
      <RecipeLibrary onOpenRecipe={onOpenRecipe} />
    </>
  )
}
