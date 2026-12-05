import { ASK_MESSAGES } from '../messages.js'
import { useChatBot } from './ChatBot.jsx'

/** "Ask about this recipe" at the end of a recipe: opens the chat bubble on this recipe's chat. */
export default function RecipeAsk({ recipe }) {
  const { askAbout } = useChatBot()
  return (
    <button type="button" className="btn btn-ghost ask-open" onClick={() => askAbout(recipe)}>
      {ASK_MESSAGES.aboutRecipe}
    </button>
  )
}
