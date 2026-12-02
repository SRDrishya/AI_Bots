# BhojanaMitra

Your friend in the kitchen. Give it the ingredients you have and it suggests recipes you can make,
then helps you cook them.

The app is built in parts. Recipe search is one part, not the whole app:

| Part | What it does | Status |
|------|--------------|--------|
| Recipe finder | Answers from saved recipes using RAG, matched to your ingredients | Next |
| Cook along | Shows one step at a time while you cook | Later |
| Kitchen timers | Timers started from recipe steps, several at once | Later |
| My recipes | Save your own recipes | Later |

Right now the home page and the ingredient picker are in place.

## Run

```bash
cd BhojanaMitra
python -m venv .venv
.venv\Scripts\activate        # Windows  (source .venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
python -m app
```

Open http://127.0.0.1:8020. Set `PORT` or `HOST` in a `.env` file to change them.

## Tests

```bash
pytest
```

## Layout

```
app/
  main.py     FastAPI app: /api routes and the page at /
  config.py   settings from .env
static/
  index.html  the web page
tests/
```
