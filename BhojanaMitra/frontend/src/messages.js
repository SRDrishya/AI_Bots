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

export const LOAD_RECIPES_FAILED = "Couldn't load your recipes. Please refresh the page."
