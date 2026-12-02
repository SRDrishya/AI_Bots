# BhojanaMitra

Your friend in the kitchen. Give it the ingredients you have and it suggests recipes you can make,
then helps you cook them.

The app is built in parts. Recipe search is one part, not the whole app:

| Part | What it does | Status |
|------|--------------|--------|
| Recipe library | Drop recipe files (text, PDF, photos) in a folder; AI converts them into structured recipes | Ready |
| Recipe finder | Answers from the saved recipes using RAG, matched to your ingredients | Next |
| Cook along | Shows one step at a time while you cook | Later |
| Kitchen timers | Timers started from recipe steps, several at once | Later |

## Adding recipes

Put recipe files in the `recipes/` folder. Sub-folders are fine.

| Type | Examples |
|------|----------|
| Text | `.txt`, `.md`: typed notes, a WhatsApp message, a page copied from a website |
| PDF | `.pdf`: cookbook pages, including scanned ones |
| Images | `.jpg`, `.jpeg`, `.png`, `.webp`: a photo of a handwritten recipe card |

While the app runs it checks the folder every 15 seconds (`SCAN_SECONDS`):

- **New file**: AI reads it and saves each recipe in it to `data/recipes/<id>.json`.
- **Changed file**: converted again, and its old recipes are replaced.
- **Deleted file**: its recipes are removed.
- **Unchanged file**: skipped, so there's no AI cost.

One file can hold several recipes (`recipes/chutneys.txt` holds two). A file that fails to convert
is not retried on its own. It is retried when you change it or press **Check folder now**. If no
AI key is set, files wait and are converted as soon as a key is added.

The files in `recipes/` are the originals and are committed to git. `data/` is generated, is not
committed, and can be deleted at any time; everything is then converted again.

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

## Setup

The backend is FastAPI (Python) and the UI is React (Vite), the same setup as SpendLens.

```bash
cd BhojanaMitra
python -m venv .venv
.venv\Scripts\activate        # Windows  (source .venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
copy .env.example .env        # then add GEMINI_API_KEY and/or ANTHROPIC_API_KEY

cd frontend
npm install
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
  main.py               FastAPI app: /api routes, and serves the built UI
  config.py             settings from .env
  models.py             recipe format
  services/
    library.py          watches the recipes folder, keeps converted recipes in sync
    converter.py        the AI prompt that turns a file into recipes
    reader.py           reads text / PDF / image files for the AI
    ai.py               Gemini first, Claude as fallback
    gemini.py, claude.py
recipes/                your recipe files (input)
data/                   converted recipes (generated, not in git)
frontend/               React UI (Vite)
  src/App.jsx           page layout
  src/components/       Header, PantryCard (ingredient picker), RecipeLibrary,
                        RecipeCard, RecipeDetail, Roadmap
  src/api.js            calls to the backend
  src/styles.css        kitchen colour palette
tests/
```
