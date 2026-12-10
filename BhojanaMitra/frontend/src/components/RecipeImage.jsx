/**
 * A recipe's picture: the real photo or AI picture when there is one, else a drawn placeholder (a
 * coloured panel with an icon for the kind of dish), so every card looks complete.
 *   size: "card" (search results), "thumb" (list rows), "hero" (top of an open recipe)
 */
const KINDS = [
  [/chicken|mutton|fish|prawn|meat|kebab|65/, '🍗', ['#f6d2b8', '#e9a77e']],
  [/egg|omelette|omelet/, '🍳', ['#fff1c2', '#f5cf6b']],
  [/biryani|pulao|rice|chitranna|pongal|khichdi/, '🍚', ['#fbe9c9', '#f2c27a']],
  [/chutney|raita|pickle|dip/, '🥣', ['#e3f0d9', '#a9cf8f']],
  [/sambar|rasam|dal|curry|masala|gravy|korma|kurma/, '🍛', ['#fbd9c4', '#e9946a']],
  [/dosa|idli|uttapam|roti|chapati|paratha|naan|puri/, '🫓', ['#f7e6cf', '#dcb98a']],
  [/sweet|payasam|kheer|halwa|laddu|cake|dessert/, '🍮', ['#f9dde6', '#eca8bf']],
  [/fry|poriyal|thoran|sabzi|vegetable|potato|aloo/, '🥘', ['#e6efd2', '#b9cf86']],
]

function kindOf(recipe) {
  const text = `${recipe.title} ${recipe.tags?.join(' ') ?? ''}`.toLowerCase()
  return KINDS.find(([pattern]) => pattern.test(text)) ?? [null, '🍲', ['#fde3c6', '#f2a33a']]
}

export default function RecipeImage({ recipe, size = 'card' }) {
  if (recipe.image) {
    return (
      <div className={`recipe-image ${size}`}>
        <img src={recipe.image.url} alt={recipe.title} loading="lazy" decoding="async" />
      </div>
    )
  }
  const [, icon, [from, to]] = kindOf(recipe)
  return (
    <div className={`recipe-image ${size} placeholder`} style={{ background: `linear-gradient(135deg, ${from}, ${to})` }}
      role="img" aria-label={recipe.title}>
      <span aria-hidden="true">{icon}</span>
    </div>
  )
}
