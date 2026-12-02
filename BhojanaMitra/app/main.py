"""FastAPI app: JSON API under /api plus the single-page UI at /.

The assistant grows in parts (recipe library, recipe search with RAG, cook-along, kitchen timers).
Each part has its own module under app/services and its own /api routes; recipe search is one
part of the app, not the whole app.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.config import FRONTEND_DIST, get_settings
from app.models import Recipe
from app.services import ai
from app.services.library import RecipeLibrary
from app.services.reader import SUPPORTED

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    library = RecipeLibrary(settings.recipes_dir, settings.data_dir)
    app.state.library = library
    watcher = asyncio.create_task(library.watch(settings.scan_seconds))
    log.info("Watching %s for recipe files (every %ss)", settings.recipes_dir, settings.scan_seconds)
    yield
    watcher.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await watcher


app = FastAPI(title="BhojanaMitra", lifespan=lifespan)


def _library(request: Request) -> RecipeLibrary:
    return request.app.state.library


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "app": "BhojanaMitra"}


@app.get("/api/recipes")
def list_recipes(request: Request) -> list[Recipe]:
    return _library(request).list_recipes()


@app.get("/api/recipes/{recipe_id}")
def get_recipe(recipe_id: str, request: Request) -> Recipe:
    recipe = _library(request).get_recipe(recipe_id)
    if recipe is None:
        raise HTTPException(404, "Recipe not found")
    return recipe


@app.get("/api/library")
def library_status(request: Request) -> dict:
    library = _library(request)
    return {
        "folder": str(library.recipes_dir),
        "supported": sorted(SUPPORTED),
        "ai_ready": ai.ai_available(),
        "ai_hint": None if ai.ai_available() else ai.NO_KEY_HINT,
        "working_on": library.working_on,
        "last_scan": library.last_scan,
        "files": [r.model_dump() for r in library.file_records()]
                 + [{"file": name, "status": "waiting", "recipe_ids": [], "error": None} for name in library.waiting],
    }


@app.post("/api/library/scan")
async def scan_now(request: Request) -> dict:
    """Check the folder right away, and retry files that failed before."""
    return await _library(request).scan(retry_failed=True)


# ---------- the React UI (frontend/, built into frontend/dist) ----------
NOT_BUILT_PAGE = """<!doctype html><meta charset="utf-8"><title>BhojanaMitra</title>
<body style="font-family:system-ui;background:#fff6e9;color:#3b2416;padding:40px;line-height:1.6">
<h1 style="color:#c8442b">BhojanaMitra</h1>
<p>The API is running, but the web UI hasn't been built yet. Either:</p>
<ul><li>build it once: <code>cd frontend &amp;&amp; npm install &amp;&amp; npm run build</code>, then reload this page, or</li>
<li>while developing: <code>cd frontend &amp;&amp; npm run dev</code> and open <a href="http://localhost:5174">localhost:5174</a></li></ul>
</body>"""

if (FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404)
    index = FRONTEND_DIST / "index.html"
    if not index.exists():
        return HTMLResponse(NOT_BUILT_PAGE)
    return FileResponse(index)
