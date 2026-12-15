// Every message the user sees about uploads lives here. The backend only sends codes.

export const UPLOAD_MESSAGES = {
  uploading: () => 'Uploading…',
  reading: () => 'Reading the recipe…',
  added: ({ recipes, library }) => {
    const names = recipes.map((r) => r.title).join(', ')
    return library === 'shared' ? `Shared with everyone: ${names}` : `Added to your recipes: ${names}`
  },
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

export const LOGIN_MESSAGES = {
  title: 'Sign in to BhojanaMitra',
  intro: 'Sign in to search recipes and keep your own. Use your mobile number or your Google account.',
  google: 'Continue with Google',
  or: 'or use your mobile number',
  phoneLabel: 'Mobile number',
  sendCode: 'Send code',
  sending: 'Sending…',
  codeLabel: (phone) => `Enter the 6-digit code sent to ${phone}`,
  verify: 'Verify and sign in',
  verifying: 'Checking…',
  changeNumber: 'Use a different number',
  resend: 'Send a new code',
  unavailable: 'Sign-in isn’t available right now. Please try again later.',
  // Firebase error codes -> what the person reads.
  errors: {
    'auth/invalid-phone-number': 'That mobile number doesn’t look right. Check it and try again.',
    'auth/missing-phone-number': 'Enter your mobile number first.',
    'auth/invalid-verification-code': 'That code isn’t right. Check the SMS and try again.',
    'auth/missing-verification-code': 'Enter the 6-digit code from the SMS.',
    'auth/code-expired': 'That code has expired. Send a new one.',
    'auth/too-many-requests': 'Too many tries. Please wait a few minutes and try again.',
    'auth/quota-exceeded': 'We can’t send more codes right now. Please try Google, or try again later.',
    'auth/captcha-check-failed': 'We couldn’t check that you’re not a robot. Please try again.',
    'auth/popup-closed-by-user': 'The Google window was closed before signing in.',
    'auth/cancelled-popup-request': 'The Google window was closed before signing in.',
    'auth/popup-blocked': 'Your browser blocked the Google window. Allow pop-ups for this site and try again.',
    'auth/network-request-failed': 'Couldn’t connect. Check your internet and try again.',
    'auth/unauthorized-domain': 'Sign-in isn’t available on this address yet.',
    'auth/operation-not-allowed': 'This way of signing in isn’t switched on yet.',
  },
  fallback: 'Sign-in didn’t work. Please try again.',
}

export const loginError = (error) => LOGIN_MESSAGES.errors[error?.code] ?? LOGIN_MESSAGES.fallback

export const ACCOUNT_MESSAGES = { myRecipes: 'My recipes', signOut: 'Sign out' }

export const TEMPLATE_MESSAGES = {
  summary: '✍️ Typing a recipe? Use this layout',
  why: 'Recipes typed like this are added straight away. Other files are read for you too; they just take a little longer.',
  example: `Tomato Rice - quick lunchbox rice
Serves 3. Takes about 40 minutes.

Ingredients
rice 1 cup, washed and soaked 20 minutes
tomatoes 3, chopped
onion 1, sliced
green chilli 2, slit
oil 2 tbsp
salt to taste

Method
1. Heat oil, add mustard and cumin, let them splutter.
2. Add onion and green chilli, fry 4 minutes till golden.
3. Add tomatoes and salt, cook 6 minutes till mushy.
4. Add the rice and 2 cups water, pressure cook 2 whistles.

Notes: goes well with raita.`,
}

export const UPLOAD_CHOICE = {
  question: (count) => `Who should see ${count === 1 ? 'this recipe' : 'these recipes'}?`,
  private: 'Only me',
  privateHint: 'Kept in your own recipes',
  shared: 'Share with everyone',
  sharedHint: 'Added to the shared library for all users',
  cancel: 'Cancel',
}

export const LIBRARY_LABELS = {
  mine: '🔒 Only you',
  shared: '🌍 Shared',
  sharedByMe: '🌍 Shared by you',
  saved: '⭐ Saved',
  filters: { all: 'All', uploaded: 'Uploaded by me', saved: 'Saved' },
  pick: 'Pick a recipe from the list to see it here.',
  emptyFilter: {
    uploaded: 'You haven’t uploaded any recipes yet. Use the upload box above.',
    saved: 'No saved recipes yet. Open Browse recipes and tap ☆ on the ones you like.',
  },
  nothingYet: 'Nothing here yet. Upload your own recipe above, or',
  goBrowse: 'browse the recipe collection and save the ones you like →',
}

export const BROWSE_MESSAGES = {
  title: 'Browse recipes',
  intro: 'Every recipe in the collection. Tap ☆ to save one to My recipes.',
  nothing: 'There are no recipes in the collection yet.',
  namePlaceholder: 'Filter by name…',
  noName: (text) => `No recipe names contain “${text}”.`,
  count: (n) => `${n} recipe${n === 1 ? '' : 's'}`,
}

export const DIET_FILTER = {
  label: 'Veg or non-veg',
  any: 'All',
  veg: 'Veg',
  'non-veg': 'Non-veg',
  emptyList: (diet) => `No ${diet === 'veg' ? 'veg' : 'non-veg'} recipes here.`,
}

export const SAVE_MESSAGES = {
  save: '☆ Save to My recipes',
  saved: '★ Saved to My recipes',
  unsaveHint: 'Click to remove it from My recipes',
  saveShort: 'Save to My recipes',
  removeShort: 'Remove from My recipes',
  failed: 'Couldn’t save that right now. Please try again.',
}

export const LOAD_RECIPES_FAILED = "Couldn't load your recipes. Please refresh the page."

const quoted = (terms) => terms.map((t) => `“${t}”`).join(', ')

export const SEARCH_MESSAGES = {
  needTerm: 'Type a dish name or an ingredient first.',
  searching: 'Looking through your recipes…',
  failed: "Couldn't search right now. Please try again.",
  noMatch: (terms, diet = 'any') => diet === 'any'
    ? `No recipes found for ${quoted(terms)}. Try another dish or ingredient.`
    : `No ${diet} recipes found for ${quoted(terms)}. Try another dish, or choose “All”.`,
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

export const ASK_MESSAGES = {
  nav: 'Ask',
  title: 'Ask BhojanaMitra',
  intro: 'Ask about a recipe, an ingredient or a kitchen problem. Answers are instant.',
  aboutRecipe: '💬 Ask about this recipe',
  placeholder: 'e.g. What can I use instead of tamarind?',
  recipePlaceholder: 'e.g. Can I make it for 6 people?',
  send: 'Ask',
  thinking: 'Looking it up…',
  newChat: '＋ New',
  backToChat: '← Back',
  close: 'Close the chat',
  history: '🗂 Chats',
  noHistory: 'Nothing asked yet. Your questions and answers will be kept here.',
  aboutLabel: 'About',
  questions: (n) => `${n} question${n === 1 ? '' : 's'}`,
  deleteChat: 'Delete this chat',
  confirmDelete: 'Delete this chat? This can’t be undone.',
  start: 'Hi! Ask me about a recipe, an ingredient or a kitchen problem. Or tap one of these:',
  startRecipe: 'Ask me anything about this recipe. Or tap one of these:',
  // Where an answer comes from, by its kind.
  source: {
    recipe: '📖 From the recipe',
    scaled: '📖 Worked out from the recipe',
    tip: '💡 Kitchen tip, not from the recipe itself',
    general: '💡 General kitchen tip',
    ai: '✨ New answer, not checked by our team yet',
  },
  offTopic: 'I can only help with cooking and food. Try asking about a recipe, an ingredient or a kitchen problem.',
  helpful: 'Did this help?',
  thanks: 'Thanks for telling us!',
  yes: 'Yes, this helped',
  no: 'No, this didn’t help',
  answering: (question) => `Answering: “${question}”`,
  suggest: 'Here are some recipes you could make:',
  needRecipe: 'Which recipe? Ask like “Tomato Rice for 6 people”, or ask from inside the recipe.',
  unanswered: 'I can’t answer that right now. I’ve noted your question so an answer can be added soon.',
  tryThese: 'Maybe one of these helps:',
  related: 'People also ask:',
  fromRecipes: 'Recipe',
  loadFailed: 'Couldn’t load your chats. Please refresh the page.',
  errors: {
    empty_question: 'Type a question first.',
    question_too_long: 'That question is too long. Please keep it shorter.',
    not_found: 'That recipe or chat isn’t available any more.',
    network: 'Couldn’t reach BhojanaMitra. Check your connection and try again.',
  },
  fallbackError: 'Something went wrong. Please try again.',
  retry: 'Try again',
}

export const REVIEW_MESSAGES = {
  menu: 'Review questions',
  title: 'Review questions',
  intro: 'New questions people asked. Approved ones are added to the shared answers for everyone.',
  pending: 'Waiting',
  approved: 'Approved',
  aiRecipes: 'AI-written recipes',
  photos: 'Photos to pick',
  photosIntro: 'Shared recipes without a photo. Find one for each; it shows on cards and at the top of the recipe.',
  nothingPhotos: 'Every shared recipe has a photo.',
  nothingAi: 'No AI-written recipes yet.',
  aiIntro: 'Written by AI for side dishes that weren’t in the collection. Removed ones aren’t written again.',
  written: (date) => `written ${date}`,
  confirmRemoveRecipe: (title) => `Remove the ${title} recipe? It won’t be written again.`,
  nothingPending: 'Nothing waiting for review.',
  nothingApproved: 'Nothing approved yet.',
  general: 'General question',
  about: (title) => `About ${title}`,
  asked: (n) => `asked ${n} time${n === 1 ? '' : 's'}`,
  votes: (up, down) => `👍 ${up} · 👎 ${down}`,
  askedAs: (text) => `Asked as: “${text}”`,
  question: 'Question (as shown to people)',
  answer: 'Answer',
  noAnswer: 'No answer yet: write one before approving.',
  approve: 'Approve',
  reject: 'Reject',
  remove: 'Remove',
  confirmRemove: 'Remove this answer from the shared answers?',
  notAdmin: 'Only admins can review questions.',
  loadFailed: 'Couldn’t load the questions. Please refresh the page.',
  errors: {
    empty_answer: 'Write both the question and the answer first.',
    recipe_gone: 'That recipe has been removed, so this can’t be added for it.',
    not_found: 'Already reviewed (maybe in another tab).',
  },
  fallbackError: 'Couldn’t save that. Please try again.',
}

export const reviewError = (error) => REVIEW_MESSAGES.errors[error?.detail?.reason] ?? REVIEW_MESSAGES.fallbackError

export const askError = (error) => ASK_MESSAGES.errors[error?.detail?.reason] ?? ASK_MESSAGES.fallbackError

export const GOES_WITH_MESSAGES = {
  title: 'Goes well with',
  open: (title) => `Open the ${title} recipe`,
  write: 'Not in the recipes yet: tap and BhojanaMitra will write it (about a minute)',
  writing: (name) => `✨ Writing ${name}…`,
  notYet: 'Not in the recipes yet',
  writeFailed: 'Couldn’t write that recipe right now. Please try again later.',
  openFailed: 'Couldn’t open that recipe. Please try again.',
  aiWritten: '✨ AI-written recipe',
  aiWrittenHint: 'Written by AI as a side dish suggestion. Check amounts and times as you cook.',
}

export const IMAGE_MESSAGES = {
  find: '🔍 Find a photo',
  change: '🔍 Change photo',
  upload: '📷 Upload my own',
  remove: 'Remove photo',
  uploading: 'Uploading…',
  searchLabel: 'Search words, e.g. the dish name',
  search: 'Search',
  close: 'Close',
  searching: 'Looking for photos…',
  saving: 'Saving…',
  noResults: 'No photos found. Try other words, such as another name for the dish.',
  pickHint: 'Openly licensed photos from Openverse. Pick one that shows this dish; its credit is shown with it.',
  searchFailed: 'Couldn’t search for photos right now. Please try again in a moment.',
  pickFailed: 'Couldn’t use that photo. Please pick another.',
  errors: {
    not_an_image: 'That file isn’t a picture. Use a JPG, PNG or WebP photo.',
    too_big: 'That photo is too big (8 MB at most).',
    not_allowed: 'Only the person who added this recipe can change its photo.',
    photo_search_failed: 'Couldn’t get that photo right now. Please try another.',
  },
  failed: 'Couldn’t save the photo. Please try again.',
}

export const TIMER_MESSAGES = {
  title: 'Kitchen timers',
  start: (minutes) => `⏲ Start ${minutes} min timer`,
  startShort: (minutes) => `⏲ ${minutes} min`,
  startHint: 'Start a kitchen timer for this step',
  running: (clock) => `⏲ ${clock} left`,
  done: '⏰ Time’s up!',
  notifyTitle: '⏰ Time’s up!',
  pause: 'Pause',
  resume: 'Resume',
  addMinute: '+1 min',
  stop: 'Stop timer',
  stopAlarm: 'Stop alarm',
  tooMany: 'That’s a lot of timers: stop one before starting another.',
  saveFailed: 'Couldn’t save your timers. They still run on this page.',
}

export const COOK_MESSAGES = {
  button: '👩‍🍳 Cook along',
  buttonHint: 'Step by step, hands-free, with timers',
  loadFailed: 'Couldn’t open this recipe. Please go back and try again.',
  exit: '✕ Stop cooking',
  exitHint: 'You can carry on later, from any device',
  ready: 'Getting ready',
  howMany: 'How many people are you cooking for?',
  recipeServes: (n) => `The recipe is for ${n}.`,
  servesUnknown: 'The recipe doesn’t say how many it serves, so amounts are as written.',
  fewer: 'One fewer person',
  more: 'One more person',
  people: (n) => `${n} ${n === 1 ? 'person' : 'people'}`,
  gather: 'Gather your ingredients',
  gatherHint: 'Tick each one when it’s on the counter.',
  gathered: (have, all) => `${have} of ${all} ready`,
  toTaste: 'adjust to taste',
  optional: 'optional',
  startCooking: 'Start cooking →',
  stepOf: (n, total) => `Step ${n} of ${total}`,
  forThisStep: 'For this step',
  allIngredients: 'All ingredients',
  back: '← Back',
  next: 'Next →',
  finish: 'Finish ✓',
  readAloud: '🔊 Read aloud',
  repeat: '🔁 Repeat',
  voice: '🎤 Voice commands',
  voiceListening: '🎤 Listening…',
  voiceHelp: 'Say “next”, “back”, “repeat”, “start timer” or “stop alarm”.',
  voiceBlocked: 'The microphone is blocked. Allow it in the browser’s address bar to use voice commands.',
  voiceUnsupported: 'Voice commands work in Chrome and Edge.',
  voicePrivacy: 'Your browser sends what you say to its speech service to understand it.',
  keys: 'Keyboard: ← → to move between steps.',
  doneTitle: '🎉 Enjoy your meal!',
  doneText: (title) => `You’ve finished cooking ${title}.`,
  doneHome: 'Done',
  againFromStart: 'Start again',
  continue: (title, step) => `👩‍🍳 You were cooking ${title}${step ? ` (step ${step})` : ''}.`,
  continueGo: 'Continue →',
  continueDrop: 'No thanks',
}
