"""FastAPI app: JSON API under /api plus the single-page UI at /.

The assistant grows in parts (recipe library, recipe search with RAG, cook-along, kitchen timers).
Each part has its own module under app/services and its own /api routes; recipe search is one
part of the app, not the whole app.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.config import FRONTEND_DIST, get_settings
from app.models import PublicRecipe
from app.services.library import RecipeLibrary
from app.services.reader import MAX_UPLOAD_BYTES, SIZE_LIMITS_MB, UnsupportedFile
from app.services.recipe_index import RecipeIndex
from app.services.search import search

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    library = RecipeLibrary(settings.recipes_dir, settings.data_dir)
    app.state.library = library
    app.state.uploads = {}
    app.state.tasks = set()
    app.state.index = RecipeIndex(settings.data_dir)
    # Load the search model and embed any new recipes in the background, so the first search is quick.
    warm_up = asyncio.create_task(asyncio.to_thread(app.state.index.sync, library.list_recipes()))
    app.state.tasks.add(warm_up)
    warm_up.add_done_callback(app.state.tasks.discard)
    # Files can still be added straight into the recipes folder on the server; the watcher picks them up.
    watcher = asyncio.create_task(library.watch(settings.scan_seconds))
    log.info("Watching %s for recipe files (every %ss)", settings.recipes_dir, settings.scan_seconds)
    yield
    watcher.cancel()
    for task in app.state.tasks:
        task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await watcher


app = FastAPI(title="BhojanaMitra", lifespan=lifespan)


def _library(request: Request) -> RecipeLibrary:
    return request.app.state.library


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "app": "BhojanaMitra"}


# Recipes are returned without internal details (source file, AI model): see PublicRecipe.
@app.get("/api/recipes", response_model=list[PublicRecipe])
def list_recipes(request: Request):
    return _library(request).list_recipes()


@app.get("/api/recipes/{recipe_id}", response_model=PublicRecipe)
def get_recipe(recipe_id: str, request: Request):
    recipe = _library(request).get_recipe(recipe_id)
    if recipe is None:
        raise HTTPException(404, "Recipe not found")
    return recipe


# ---------- search ----------

MAX_SEARCH_TERMS = 30


@app.get("/api/search")
def search_recipes(request: Request, terms: list[str] = Query(default=[])) -> dict:
    """One search box: a dish name, your ingredients, or an idea. ?terms=tomato rice  or
    ?terms=tomato&terms=onion. Returns {mode: dish|ingredients|similar|none, results: [...]};
    each result: {recipe, matched, have, missing, checked, can_make}."""
    terms = [t[:80] for t in terms[:MAX_SEARCH_TERMS]]
    recipes = _library(request).list_recipes()
    index: RecipeIndex = request.app.state.index
    outcome = search(recipes, terms, similarity=lambda query: index.similarities(query, recipes))
    return {
        "mode": outcome.mode,
        "results": [
            {"recipe": PublicRecipe.model_validate(r.recipe, from_attributes=True).model_dump(),
             "matched": r.matched_terms, "have": r.have, "missing": r.missing, "checked": r.checked,
             "can_make": r.can_make}
            for r in outcome.results
        ],
    }


# ---------- uploads ----------
# The API returns status and reason codes only; the React UI decides what to say. Where files are
# stored, which AI read them and raw AI errors stay on the server (they're in the log).
#
# Upload view: {id, status, reason, limit_mb, recipes}
#   status: reading | added | no_recipe | failed | rejected
#   reason (failed/rejected): read_failed | unsupported_type | empty | too_big (+ limit_mb) | too_many_files

MAX_FILES_PER_UPLOAD = 20


@app.get("/api/uploads/rules")
def upload_rules() -> dict:
    """What the UI may upload, so it can check files before sending them."""
    return {"types": SIZE_LIMITS_MB, "max_files": MAX_FILES_PER_UPLOAD}


def _uploads(request: Request) -> dict[str, str]:
    return request.app.state.uploads   # upload id -> file name in the recipes folder


def _start_conversion(request: Request, name: str, retry: bool = False) -> None:
    task = asyncio.create_task(_library(request).convert_now(name, retry_failed=retry))
    request.app.state.tasks.add(task)               # keep a reference until it finishes
    task.add_done_callback(request.app.state.tasks.discard)


def _upload_view(request: Request, upload_id: str) -> dict:
    name = _uploads(request).get(upload_id)
    if name is None:
        raise HTTPException(404, "Upload not found")
    library = _library(request)
    state, record = library.file_state(name)
    view = {"id": upload_id, "status": state, "reason": None, "limit_mb": None, "recipes": []}
    if state == "converted":
        view["status"] = "added"
        recipes = (library.get_recipe(rid) for rid in record.recipe_ids)
        view["recipes"] = [{"id": r.id, "title": r.title} for r in recipes if r]
    elif state in ("failed", "unsupported"):
        view["status"] = "failed"
        view["reason"] = "read_failed"
    return view


def _rejected(file_name: str, reason: str, limit_mb: int | None = None) -> dict:
    return {"id": None, "file_name": file_name, "status": "rejected", "reason": reason, "limit_mb": limit_mb,
            "recipes": []}


@app.post("/api/uploads")
async def upload_recipes(request: Request, files: list[UploadFile] = File(...)) -> list[dict]:
    """Save uploaded recipe files and start reading them. Each file gets its own result."""
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(400, {"reason": "too_many_files", "max_files": MAX_FILES_PER_UPLOAD})
    library = _library(request)
    results = []
    for upload in files:
        file_name = Path(upload.filename or "recipe").name
        data = await upload.read(MAX_UPLOAD_BYTES + 1)
        try:
            name = library.save_upload(file_name, data)
        except UnsupportedFile as exc:
            results.append(_rejected(file_name, exc.reason, exc.limit_mb))
            continue
        upload_id = uuid.uuid4().hex
        _uploads(request)[upload_id] = name
        _start_conversion(request, name)
        results.append({**_upload_view(request, upload_id), "file_name": file_name})
    return results


@app.get("/api/uploads/{upload_id}")
def upload_status(upload_id: str, request: Request) -> dict:
    return _upload_view(request, upload_id)


@app.post("/api/uploads/{upload_id}/retry")
async def retry_upload(upload_id: str, request: Request) -> dict:   # async: it starts a task on the event loop
    name = _uploads(request).get(upload_id)
    if name is None:
        raise HTTPException(404, "Upload not found")
    _library(request).pending.add(name)   # shows as "reading" straight away
    _start_conversion(request, name, retry=True)
    return _upload_view(request, upload_id)


# ---------- the React UI (frontend/, built into frontend/dist) ----------
# All pages are React. The backend only serves the built files.
NOT_BUILT = ("The BhojanaMitra UI isn't built yet. Run `npm install` and `npm run build` in the frontend "
             "folder, or use `npm run dev` and open http://localhost:5174.")

if (FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404)
    index = FRONTEND_DIST / "index.html"
    if not index.exists():
        return PlainTextResponse(NOT_BUILT, status_code=503)
    return FileResponse(index)
