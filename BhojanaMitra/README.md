# BhojanaMitra

Your friend in the kitchen. Give it the ingredients you have and it suggests recipes you can make,
then helps you cook them.

The app is built in parts. Recipe search is one part, not the whole app:

| Part | What it does | Status |
|------|--------------|--------|
| Recipe library | Upload recipe files (text, PDF, photos); AI converts them into structured recipes | Ready |
| Recipe finder | Answers from the saved recipes using RAG, matched to your ingredients | Next |
| Cook along | Shows one step at a time while you cook | Later |
| Kitchen timers | Timers started from recipe steps, several at once | Later |

## Adding recipes

On the page, press **Upload recipes** (or drag files onto the upload box). Several files at once are fine.

| Type | Examples | Limit |
|------|----------|-------|
| Text | `.txt`, `.md`: typed notes, a WhatsApp message, a page copied from a website | 1 MB |
| PDF | `.pdf`: cookbook pages, including scanned ones | 30 MB |
| Images | `.jpg`, `.jpeg`, `.png`, `.webp`: a photo of a handwritten recipe card | 5 MB |

Each upload shows its own progress: *Reading the recipe…*, then *Added Tomato Rice* (one file can
hold several recipes), or a short message with **Try again** if it couldn't be read. The page never
shows where files are stored, which AI read them, or raw AI errors. Those details are in the server log.

### Behind the scenes

- Uploads are saved to `recipes/uploads/` (unsafe characters in the name are replaced, and an
  existing name gets `-2`, `-3`…). Uploading the same content twice stores it once.
- Conversion starts right away. Each recipe is saved to `data/recipes/<id>.json`.
- The app also watches the whole `recipes/` folder every 15 seconds (`SCAN_SECONDS`), so files
  can still be added on the server directly. A new file is converted, a changed file is converted
  again (its old recipes are replaced), a deleted file's recipes are removed, and an unchanged file
  is skipped, so there's no AI cost.
- A file that fails is not retried on its own; it's retried on **Try again** or when the file changes.
- When the AI instructions improve, `CONVERTER_VERSION` in `app/services/converter.py` goes up and
  every file is converted again automatically.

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
  src/components/       Header, PantryCard (ingredient picker), RecipeLibrary, UploadRecipes,
                        RecipeCard, RecipeDetail, Roadmap
  src/api.js            calls to the backend
  src/styles.css        kitchen colour palette
tests/
```
