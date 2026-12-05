import { createContext, useContext } from 'react'

/** Opens a recipe in the pop-up from anywhere (e.g. a "Goes well with" link inside another recipe). */
export const RecipeOpenerContext = createContext(() => {})
export const useOpenRecipe = () => useContext(RecipeOpenerContext)
