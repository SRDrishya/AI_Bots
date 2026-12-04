# BhojanaMitra

Your friend in the kitchen. Give it the ingredients you have and it suggests recipes you can make,
then helps you cook them.

The app is built in parts. Recipe search is one part, not the whole app:

| Part | What it does | Status |
|------|--------------|--------|
| Recipe library | Upload recipe files (text, PDF, photos); AI converts them into structured recipes | Ready |
| Recipe search | One box for a dish name, your ingredients, or an idea; semantic index (RAG retrieval) | Ready |
| Ask about recipes (RAG answers) | AI answers questions from the retrieved recipes ("what can I use instead of curd here?") | Next |
| Cook along | Shows one step at a time while you cook | Later |
| Kitchen timers | Timers started from recipe steps, several at once | Later |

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

### Behind the scenes

- Uploads are saved to `uploads/` inside the library's folder (`recipes/shared/uploads/` or
  `recipes/users/<user id>/uploads/`). Unsafe characters in the name are replaced, and an existing
  name gets `-2`, `-3`…. Uploading the same content twice to the same library stores it once.
- Conversion starts right away. Each recipe is saved to `data/<library>/recipes/<id>.json`.
- The app also watches all the recipe folders every 15 seconds (`SCAN_SECONDS`), so files can still
  be added on the server directly (put them in `recipes/shared/` to share them). A new file is
  converted, a changed file is converted again (its old recipes are replaced), a deleted file's
  recipes are removed, and an unchanged file is skipped, so there's no AI cost.
- A file that fails is not retried on its own; it's retried on **Try again** or when the file changes.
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
    recipe_index.py     semantic index over the recipes (local embeddings)
    converter.py        the AI prompt that turns a file into recipes
    reader.py           reads text / PDF / image files for the AI
    ai.py               Gemini first, Claude as fallback
    gemini.py, claude.py
recipes/                recipe files: shared/ and users/<user id>/
data/                   converted recipes and search indexes, same layout (generated, not in git)
frontend/               React UI (Vite + React Router)
  src/App.jsx           routes: /login, / (find a recipe), /recipes (my recipes); sign-in required
  src/pages/            LoginPage, HomePage (search + roadmap), RecipesPage (upload + recipes)
  src/firebase.js, src/auth.jsx   Firebase sign-in and who is signed in
  src/components/       Header, PantryCard (search box), SearchResults, RecipeLibrary, UploadRecipes,
                        RecipeCard, RecipeDetail, Roadmap, TimeBadge, LiveClock
  src/api.js            calls to the backend
  src/styles.css        kitchen colour palette
tests/
```
