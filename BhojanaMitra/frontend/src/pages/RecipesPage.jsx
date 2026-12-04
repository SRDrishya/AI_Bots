import RecipeLibrary from '../components/RecipeLibrary.jsx'

export default function RecipesPage({ changes }) {
  return (
    <>
      <section className="page-head">
        <h1>My recipes</h1>
        <p className="intro">
          Recipes you&apos;ve uploaded and ones you&apos;ve saved from the shared library.
        </p>
      </section>
      <RecipeLibrary changes={changes} />
    </>
  )
}
