# BhojanaMitra

Your friend in the kitchen. Give it the ingredients you have and it suggests recipes you can make,
then helps you cook them.

The app is built in parts. Recipe search is one part, not the whole app:

| Part | What it does | Status |
|------|--------------|--------|
| Recipe library | Upload recipe files (text, PDF, photos); AI converts them into structured recipes | Ready |
| Recipe search | One box for a dish name, your ingredients, or an idea; semantic index (RAG retrieval) | Ready |
| Ask about recipes (RAG answers) | Instant answers from ready-made Q&A for each recipe and a kitchen guide ("what can I use instead of curd?"); no AI while you wait | Ready |
| Cook along | One step at a time, hands-free: read aloud, voice commands, screen kept awake | Ready |
| Kitchen timers | Timers started from recipe steps, several at once, with an alarm | Ready |

## Finding recipes

Type into the search box and press **Find recipes**. Each chip is one search term; the search
understands three kinds (`app/services/search.py`), tried in this order:

| You type | Understood as | You see |
|---|---|---|
| `tomato rice`, `tmoto rice`, `sambar`, `chitranna`, `chutney` | a dish name (typos are fine) | only those dishes |
| `tomato`, `onion`, `rice` | your ingredients | recipes that use them, with what's missing |
| `something for breakfast`, `spicy paneer curry` | an idea | the closest recipes from the semantic index |

- The **All / Veg / Non-veg** switch (home page and My recipes) limits suggestions to one group:
  veg = veg + vegan, non-veg = meat, fish + egg (`DIET_GROUPS` in `app/models.py`; the API takes
  `diet=veg|non-veg`). Recipes whose diet the AI couldn't tell only show under All. The choice is
  remembered in the browser. Every recipe shows the green ▣ / red-brown ▲ flag with Veg, Vegan, Egg
  or Non-veg.
- A single ingredient like `tomato` is not taken as a dish name, even though "Tomato Rice" contains it.
  Separate chips that together spell a dish name (`Tomato` + `Rice`) do count as that dish.
- A dish name with ingredients (`tomato rice`, `onion`) shows the dish and checks what you have.
- Ingredient matching handles plurals and common alternatives ("tomatoes" = "tomato", "curd" =
  "yogurt"), and "dal" matches "toor dal". But "chilli" doesn't match "chilli powder", and "rice"
  doesn't match "rice flour", because those are different products. Kitchen basics (salt, oil,
  water…) and optional ingredients never count as missing. Recipes you can fully make come first,
  then those using more of your ingredients.
- Ideas use the **semantic index** (`app/services/recipe_index.py`, the retrieval part of RAG): each
  recipe's title, description, tags and ingredients are embedded with a small local model
  (`BAAI/bge-small-en-v1.5` via fastembed). It's free, needs no API key and no quota, and downloads
  once (~70 MB) into `data/models`. Only close matches are shown, so `chocolate cake` finds nothing
  instead of random recipes. New or changed recipes are embedded automatically.
- Known gap: regional names that aren't in the recipe (`thakkali sadam` for tomato rice) aren't
  found yet. That needs the converter to record other names for each dish, or a multilingual model.

## Asking about recipes

Asking is free for everyone and unlimited. Answers come from ready-made questions and answers (`app/services/faq.py`), found with the same small local
search model as recipe search (the retrieval part of RAG). It's a chat bot, in English:

- **💬 Ask** bubble in the bottom-right corner of every page (signed in): opens a chat panel that stays
  open while you move between pages (full screen on phones). Any cooking question; the All / Veg /
  Non-veg switch applies. **🗂 Chats** lists your saved chats, **＋ New** starts another.
- **Ask about this recipe**: a button at the end of every recipe (pop-up and side panel) opens the
  bubble on that recipe's chat. From the pop-up, the pop-up closes first so the chat isn't covered.

Where answers come from:

| Kind | Written by | When | Label on the page |
|---|---|---|---|
| Recipe facts | code, from the recipe | always up to date | 📖 From the recipe |
| For N people | code: amounts scaled from the recipe's servings | when asked | 📖 Worked out from the recipe |
| Recipe tips | AI (Gemini only), **once per recipe**, in the background | soon after a recipe is added or changed | 💡 Kitchen tip, not from the recipe itself |
| Kitchen knowledge | the Markdown files in `knowledge/` | whenever a file changes | 💡 General kitchen tip |
| Recipe ideas | the recipe search ("what can I make with rava?") | when asked | links to the recipes |

- **Recipe facts**: total time, servings, ingredients, how much of each, steps, cooking times,
  optional ingredients, veg / non-veg, the recipe's own notes.
- **Recipe tips**: 6-8 questions people often ask (substitutes, without onion, less spicy, storing,
  common mistakes, what to serve with), each with two other wordings. Stored in
  `data/<library>/faq/<recipe id>.json` and written again only when the recipe changes (or
  `TIP_VERSION` goes up). One recipe at a time, every `TIP_SECONDS` (60); if Gemini is busy or the
  free allowance runs out it tries again 30 minutes later. Claude is never used for this, so it costs
  nothing. Without a Gemini key everything else still works.
- **Kitchen knowledge**: `knowledge/*.md`, a starter set of substitutes, fixes, storage and basics.
  Each `## ` heading is a question (other wordings after ` | `) and the text below is the answer. Add
  or edit files any time.
- **Matching**: the question is compared with the stored questions (question to question). While a
  recipe is being talked about (open, named, or the last answer's), the dish name is read as "it" on
  both sides, so "what goes with it?" finds "What goes with Tomato Rice?". An answer needs a
  similarity of 0.78 (`ANSWER_MIN` in `app/services/ask.py`, measured: rewordings score 0.80-0.99,
  unrelated questions at most 0.62). Close misses are offered as questions to tap.
- **New questions (learning)** (`app/services/learning.py`): when nothing stored is close enough,
  Gemini answers it straight away (free allowance only, never Claude; 20 seconds per model), labelled
  **✨ New answer, not checked by our team yet**. The question (tidied by the AI, personal details
  left out) and answer go on the **review list**, `data/shared/review.json`; anyone asking the same
  thing before review gets that answer without another AI call. If the AI is busy or the allowance is
  used up, the page says the question was noted, and it goes on the list without an answer for the
  admin to write. Questions that aren't about cooking are declined and not kept.
- **Review page** (`/review`, in the menu under your name, only for `ADMINS` in `.env`): waiting
  questions, most asked first, with 👍 / 👎 counts. Edit the question and answer, then **Approve**
  (added to `data/shared/learned.json`: a stored answer for everyone from then on) or **Reject**
  (asked again later it's answered, but not listed again). Approved ones can be removed.
- **Private recipes**: questions about someone's private recipe never go on the shared list; the AI
  answer is kept in that person's own `data/users/<id>/learned.json` straight away.
- **👍 / 👎** under every answer: 👍 on an answer to a differently worded question adds those words to
  `wordings.json`, so they match directly next time; 👎 stops that wording from matching that answer
  again. Wordings are only used for matching; other people always see the original question.

Chats are saved per person in `data/users/<user id>/chats.json` (100 chats, 60 messages each; older
ones are dropped), listed under 🗂 Chats in the chat bubble, and can be deleted there. There's one chat per recipe;
asking about that recipe again continues it.

`POST /api/ask` `{question, chat_id?, recipe?: {library, id}, diet?}` returns the whole chat;
`GET /api/ask/questions[?library=&recipe_id=]` gives questions to start with; `GET /api/chats`,
`GET /api/chats/{id}`, `GET /api/chats/for-recipe/{library}/{id}`, `DELETE /api/chats/{id}`. Errors
are reason codes (`empty_question`, `question_too_long`, `bad_diet`, `not_found`).
`POST /api/chats/{id}/messages/{index}/feedback` `{helpful}`. Admins: `GET /api/admin/review`,
`POST /api/admin/review/{id}/approve` `{question, answer}`, `POST /api/admin/review/{id}/reject`,
`GET /api/admin/learned`, `DELETE /api/admin/learned/{id}` (others get `not_admin`).

## Recipe pictures

Every recipe shows a picture on its card, in list rows and at the top when opened
(`app/services/images.py`). Pictures are real photos:

- **🔍 Find a photo** searches [Openverse](https://openverse.org) (Creative Commons photos from
  Flickr, Wikimedia and others; free, no key) by the recipe's name. If the full name finds nothing,
  shorter forms are tried ("Lemon Rice (Chitranna)" -> "Lemon Rice" -> "Chitranna"; "Drumstick
  Sambar" -> "Sambar food"); the search words can be changed. A person picks the right photo: admins
  for shared recipes (Review page -> **Photos to pick** lists every shared recipe without one),
  owners for their own private recipes. The photo is downloaded once (the server only downloads
  addresses Openverse itself lists) and kept with its credit, e.g. "Photo: avlxyz, CC BY-SA 2.0",
  which is shown on the picture and links to the original, as the licences require.
- **📷 Upload my own**: a photo from your phone or computer (JPEG / PNG / WebP, up to 8 MB).
  Allowed for your own recipes, shared recipes you uploaded, and any shared recipe for admins.
- **No picture yet**: a drawn placeholder, a coloured panel with an icon for the kind of dish.
- Some Openverse photos are "NC" (non-commercial) licensed; if the app is ever used commercially,
  pick only CC0 / CC BY / CC BY-SA ones (the credit shows the licence).
- Pictures are stored as WebP (at most 1024 px) in `media/shared/` and `media/users/<id>/` (not in
  `recipes/`, where the watcher would read photos as recipes); pictures of removed recipes are
  cleaned up by the folder watcher. The page loads them from signed addresses (`/media/...?sig=`)
  because an `<img>` can't send the sign-in token; the secret is in `data/.image_secret`.
  `media/users/` is not committed.

`GET /api/recipes/{library}/{id}/photo-search[?q=]`, `POST .../image/pick` `{photo_id}`,
`POST .../image` (file upload), `DELETE .../image`; admins: `GET /api/admin/photos-needed`. Reason
codes: `not_allowed`, `not_an_image`, `too_big`, `photo_search_failed`. Every recipe in the API has
`image: {url, source: openverse | photo, credit} | null` and `can_change_image`.

## Goes well with (side dishes)

When a recipe's tips are written (once per recipe, Gemini), the AI also lists 2-4 dishes it goes well
with, starting with the ones its notes mention ("Cucumber Raita", "Potato Fry"). They're shown under
**Goes well with** on the recipe:

- A dish in the collection (same name, a name containing every word, e.g. "Raita" -> "Cucumber Raita",
  or a close spelling; `match_dish()` in `app/services/side_dishes.py`) opens its recipe.
- A dish that isn't there is **written by AI and added to the shared library**: in the background,
  one at a time after the tips, so most links already work; or straight away when someone taps it
  (about a minute; two people tapping the same dish share one AI call). Gemini only, so it stays in
  the free allowance; if it can't (busy, allowance used up), it tries again 30 minutes later.
- AI-written recipes are saved as readable Markdown in `recipes/shared/ai-written/` (edit or delete
  like any recipe file), carry a **✨ AI-written recipe** label, and are listed on the Review page
  (**AI-written recipes** tab), where admins can open or remove them. A removed dish isn't written
  again (`data/shared/side_dishes.json`).

`GET /api/recipes/{library}/{id}/goes-with` -> `[{name, recipe, can_write}]`;
`POST /api/recipes/{library}/{id}/goes-with` `{name}` opens it (writing it first if needed; only that
recipe's own side dishes; `cannot_write_now` if the AI can't right now). Admins:
`GET /api/admin/ai-recipes`, `DELETE /api/admin/ai-recipes/{id}`.

## Cook along and kitchen timers

**👩‍🍳 Cook along** on any recipe opens `/cook/<library>/<id>`:

1. **Getting ready**: how many people (amounts are scaled from the recipe's servings, the same code
   as Ask's "for 6 people") and a checklist to gather the ingredients.
2. **Steps**, one at a time in big text, with the ingredients that step uses and their amounts
   (matched by name in the step text, `step_ingredients()` in `app/services/cooking.py`). Big
   Back / Next buttons, ← → keys.
   - **🔊 Read aloud**: each step is spoken with the browser's own voice (free; an Indian English
     voice when the device has one), plus **🔁 Repeat**.
   - **🎤 Voice commands**: "next", "back", "repeat", "start timer", "stop alarm". Chrome and Edge
     only; those browsers send the audio to their speech service to understand it (the page says
     so). What the page itself says aloud is ignored.
   - The screen is kept awake while cooking (Wake Lock; phones and tablets).
3. **Done**: "Enjoy your meal!".

Where you are (recipe, people, step, ticked ingredients) is saved on your account
(`data/users/<id>/cooking.json`, `GET/PUT/DELETE /api/cooking`), so you can stop and carry on later
on any device: the home page offers **Continue** for two days.

**Kitchen timers**: tap a step's time (in the recipe or in cook along, or say "start timer") to start
one. Several can run at once, in a tray in the bottom-left corner of every page, and keep running
while you move around. Pause / resume, +1 min, stop. When one finishes it beeps every second (Web
Audio, no sound file) until stopped, vibrates on phones, and shows a notification if the page is in
the background (the browser asks once). Timers are saved on your account
(`data/users/<id>/timers.json`, `GET/PUT /api/timers`, up to 12), so another device shows them too.

## Signing in

Everyone signs in before using the app: with their **Google account** or their **mobile number**
(a 6-digit code by SMS). Sign-in is handled by Firebase Authentication; Apple sign-in can be added
later. The backend checks each request's Firebase token (`app/services/auth.py`), so a person only
ever gets their own private recipes.

### Sign-in setup (once)

1. Go to <https://console.firebase.google.com> and **Add project** (you can pick the existing
   Google Cloud project you use for SpendLens). Google Analytics isn't needed.
2. **Build → Authentication → Get started → Sign-in method**: enable **Google** and **Phone**.
3. **Authentication → Settings → Authorized domains**: `localhost` is there already. Add
   `127.0.0.1` too if you open the app at http://127.0.0.1:8020.
4. **Project settings → General → Your apps → Add app → Web** (no hosting needed). Copy the config
   values into `frontend/.env.local` (start from `frontend/.env.example`), then run `npm run build`.
5. Put the project id in the backend `.env`: `FIREBASE_PROJECT_ID=your-project-id`, and restart.

To try mobile sign-in without sending real SMS, add a test number and code under
**Authentication → Sign-in method → Phone → Phone numbers for testing** (e.g. `+91 99999 00000`,
code `123456`). Real SMS have a free monthly allowance on Firebase, then a small charge each.

## Shared and private recipes

| Library | Who sees it | Files | Converted data |
|---|---|---|---|
| Shared | everyone | `recipes/shared/` | `data/shared/` |
| Private | only that person | `recipes/users/<user id>/` | `data/users/<user id>/` |

Search covers the shared library plus your own private recipes. **My recipes** (in the menu under
your name) shows only what's yours: recipes you uploaded (private, or shared by you) and shared
recipes you saved. **Browse recipes** (`/browse`, `GET /api/recipes?scope=all`) lists everything you
can see; tap ☆ on a row, or **Save to My recipes** on the recipe, to save it. Saved ids are kept per person
in `data/users/<user id>/saved.json`. Cards show **🔒 Only you**, **🌍 Shared by you** or
**⭐ Saved**, with tabs for All / Uploaded by me / Saved. A private folder is created the first time
someone uploads a private recipe. The starter recipes are in the shared library.

## Adding recipes

On the **My recipes** page (`/recipes`), press **Upload recipes** (or drag files onto the upload box).
Several files at once are fine. Before uploading, the app asks **who should see them**:
**Only me** (your private recipes) or **Share with everyone** (the shared library).

| Type | Examples | Limit |
|------|----------|-------|
| Text | `.txt`, `.md`: typed notes, a WhatsApp message, a page copied from a website | 1 MB |
| PDF | `.pdf`: cookbook pages, including scanned ones | 30 MB |
| Images | `.jpg`, `.jpeg`, `.png`, `.webp`: a photo of a handwritten recipe card | 5 MB |

Each upload shows its own progress: *Reading the recipe…*, then *Added to your recipes: Tomato Rice*
or *Shared with everyone: Tomato Rice* (one file can hold several recipes), or a short message with
**Try again** if it couldn't be read. The page never shows where files are stored, which AI read
them, who shared a recipe (other than "Shared by you"), or raw AI errors. Those details stay on the
server (who shared what is recorded in `data/shared/files.json`).

### Read by code first, AI only when needed

Text and Markdown files are first read by code (`app/services/parser.py`): free and instant. It
understands the usual layouts: a title line ("Tomato Rice - quick lunchbox one" is split into title
and description), optional headings (Ingredients / Method / Steps / Notes), ingredient lines in either
order ("chicken 500 g, curry cut", "Tomatoes - 4 large", "1 cup grated coconut", "salt to taste",
"For marinade: curd 1/2 cup, ..."), numbered or plain steps (times like "5-6 mins" become timers;
whistles don't), "Serves 4" and "takes about 50 minutes", notes such as "goes well with raita".
Veg / egg / non-veg comes from the ingredients, tags from the dish name.

The code result is used only when it's confident: a title, at least 3 ingredients (most with
amounts), at least 2 steps, one recipe per file and no line it can't place. Otherwise (several
recipes in one file, a chat, a paragraph, other languages) and for every PDF and photo, the AI reads
it as before. Text files are tried even without an AI key; failed files are retried once when the
app starts. Tip: typing a recipe as title, ingredient lines, then steps always works without AI.

### Behind the scenes

- Uploads are saved to `uploads/` inside the library's folder (`recipes/shared/uploads/` or
  `recipes/users/<user id>/uploads/`). Unsafe characters in the name are replaced, and an existing
  name gets `-2`, `-3`…. Uploading the same content twice to the same library stores it once.
- Conversion starts right away. Each recipe is saved to `data/<library>/recipes/<id>.json`.
- The app also watches all the recipe folders every 15 seconds (`SCAN_SECONDS`), so files can still
  be added on the server directly (put them in `recipes/shared/` to share them). A new file is
  converted, a changed file is converted again (its old recipes are replaced), a deleted file's
  recipes are removed, and an unchanged file is skipped, so there's no AI cost.
- A file that fails is retried on **Try again**, when the file changes, or by itself every 2 hours (`RETRY_FAILED_AFTER`), so files that failed because the AI allowance ran out are converted once it is back.
- When the AI instructions improve, `CONVERTER_VERSION` in `app/services/converter.py` goes up and
  every file is converted again automatically.

The starter recipes in `recipes/shared/` are committed to git. Files people upload
(`recipes/users/`, `recipes/shared/uploads/`) are not. `data/` is generated, is not committed, and
can be deleted at any time; everything is then converted again.

### Recipe format

Each converted recipe looks like this (see `app/models.py`):

```json
{
  "id": "tomato-rice",
  "title": "Tomato Rice",
  "cuisine": "South Indian",
  "diet": "veg",
  "tags": ["lunch", "rice", "one-pot"],
  "servings": 3,
  "ingredients": [{"name": "rice", "quantity": "1", "unit": "cup", "note": "washed", "optional": false}],
  "steps": [{"text": "Soak the rice", "timer_minutes": 20}],
  "notes": "Goes well with raita",
  "source_file": "tomato-rice.txt"
}
```

`timer_minutes` is set only when the recipe states a time. Kitchen timers will use it later.

Every recipe shows a total-time badge (`time_minutes` and `time_source` in the API, worked out in
`recipe_time()` in `app/models.py`): **⏱ 45 min** when the recipe states its total time, or
**⏱ 21 min+** when it is added up from the step times. The "+" means "at least": steps without a
time (chopping, beating eggs) aren't counted. A recipe with no times at all shows no badge.

## Setup

The backend is FastAPI (Python) and the UI is React (Vite), the same setup as SpendLens.

```bash
cd BhojanaMitra
python -m venv .venv
.venv\Scripts\activate        # Windows  (source .venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
copy .env.example .env        # then add an AI key and FIREBASE_PROJECT_ID (see Sign-in setup)

cd frontend
npm install
copy .env.example .env.local  # then fill in the Firebase web config
npm run build                 # builds the UI into frontend/dist
cd ..
python -m app
```

Open http://127.0.0.1:8020. FastAPI serves the API and the built UI on this port.

### Working on the UI

Run the backend (`python -m app`) and, in a second terminal:

```bash
cd frontend
npm run dev
```

Open http://localhost:5174. Changes to the React code show up instantly, and `/api` calls are
forwarded to the backend on :8020. Run `npm run build` again when you're done so :8020 serves the
new version.

AI: Gemini goes first and Claude is the fallback, the same as InterviewPrep. Set
`AI_PROVIDER=anthropic` to put Claude first.

## Tests

```bash
pytest
```

The tests use a fake converter and make no AI calls.

## Layout

```
app/
  main.py               FastAPI app: /api routes (all need sign-in), and serves the built UI
  config.py             settings from .env
  models.py             recipe format
  services/
    auth.py             checks Firebase sign-in tokens
    libraries.py        the shared library and one private library per person
    library.py          one library: watches its folder, keeps converted recipes in sync
    search.py           one search box: dish names, ingredients, ideas
    ask.py              Ask: finds the best stored answer, scaling, recipe ideas, unanswered questions
    faq.py              the ready-made questions and answers: recipe facts, AI tips, knowledge files
    learning.py         new questions: AI answer, review list, approved Q&A, learned wordings
    cooking.py          cook along: scaled plan with ingredients per step; saved session and timers
    side_dishes.py      goes well with: side dishes matched to recipes, missing ones written by AI
    images.py           recipe pictures: Openverse photos picked by a person, or uploaded; signed addresses
    chats.py            each person's saved questions and answers
    saved.py            shared recipes each person saved
    recipe_index.py     semantic index over the recipes (local embeddings)
    converter.py        the AI prompt that turns a file into recipes
    reader.py           reads text / PDF / image files for the AI
    ai.py               Gemini first, Claude as fallback
    gemini.py, claude.py
recipes/                recipe files: shared/ and users/<user id>/
knowledge/              general kitchen questions and answers for Ask (Markdown)
data/                   converted recipes and search indexes, same layout (generated, not in git)
frontend/               React UI (Vite + React Router)
  src/App.jsx           routes: /login, / (find a recipe), /browse, /recipes (my recipes), /review (admins);
                        sign-in required. Wraps every page in the chat bubble (ChatBot)
  src/pages/            LoginPage, HomePage (search + roadmap), BrowsePage, RecipesPage, ReviewPage, CookPage
  src/timers.jsx        kitchen timers (every page) and the alarm
  src/cookTools.js      keep the screen awake, read aloud, voice commands
  src/firebase.js, src/auth.jsx   Firebase sign-in and who is signed in
  src/components/       Header, PantryCard (search box), SearchResults, RecipeLibrary, UploadRecipes,
                        RecipeCard, RecipeView, RecipeDetail, ChatBot, AskChat, RecipeAsk, DietFilter, Roadmap,
                        TimeBadge, LiveClock
  src/api.js            calls to the backend
  src/styles.css        kitchen colour palette
tests/
```
