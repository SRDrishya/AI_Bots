// Every message the user sees about uploads lives here. The backend only sends codes.

export const UPLOAD_MESSAGES = {
  uploading: () => 'Uploading…',
  reading: () => 'Reading the recipe…',
  added: ({ recipes }) => `Added ${recipes.map((r) => r.title).join(', ')}`,
  no_recipe: () => "We couldn't find a recipe in this file.",
  read_failed: () => "We couldn't read this recipe right now. Please try again in a little while.",
  unsupported_type: () => "This file type isn't supported. Upload a text file (.txt, .md), a PDF, or a photo (.jpg, .png, .webp).",
  empty: () => 'The file is empty.',
  too_big: ({ limit_mb: limitMb }) => `The file is too big. The limit for this type is ${limitMb} MB.`,
  too_many_files: ({ max_files: maxFiles }) => `Upload up to ${maxFiles} files at a time.`,
  network: () => "Couldn't reach BhojanaMitra. Check your connection and try again.",
}

/** The text for one upload item, from its status or (for problems) its reason code. */
export function uploadMessage(item) {
  const key = item.reason ?? item.status
  return (UPLOAD_MESSAGES[key] ?? UPLOAD_MESSAGES.read_failed)(item)
}

/** 75 -> "1 h 15 min", 45 -> "45 min" */
export function formatMinutes(minutes) {
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return rest ? `${hours} h ${rest} min` : `${hours} h`
}

export const TIME_MESSAGES = {
  // "stated": the recipe gives its total time. "steps": added up from the step times (at least this long).
  label: (minutes, source) => (source === 'steps' ? `${formatMinutes(minutes)}+` : formatMinutes(minutes)),
  tooltip: {
    stated: 'Total time given in the recipe',
    steps: 'Added up from the step times. Steps without a time (like chopping) aren’t counted, so allow a little longer.',
  },
  screenReader: (minutes, source) =>
    source === 'steps' ? `At least ${formatMinutes(minutes)}` : `Takes ${formatMinutes(minutes)}`,
}

export const LOAD_RECIPES_FAILED = "Couldn't load your recipes. Please refresh the page."

const quoted = (terms) => terms.map((t) => `“${t}”`).join(', ')

export const SEARCH_MESSAGES = {
  needTerm: 'Type a dish name or an ingredient first.',
  searching: 'Looking through your recipes…',
  failed: "Couldn't search right now. Please try again.",
  noMatch: (terms) => `No recipes found for ${quoted(terms)}. Try another dish or ingredient.`,
  addMore: 'Add more recipes in My recipes →',
  // Heading above the results, by how the search was understood.
  heading: {
    dish: (count) => (count === 1 ? 'Here is your recipe' : `${count} recipes with that name`),
    ingredients: (count) => `${count} recipe${count === 1 ? '' : 's'} you can try with your ingredients`,
    similar: (count) => `Closest match${count === 1 ? '' : 'es'} in your recipes`,
  },
  canMake: 'You have everything',
  missing: (items) => `Missing: ${items.join(', ')}`,
  uses: (terms) => `Uses your ${terms.join(', ')}`,
  open: 'Open recipe →',
}
