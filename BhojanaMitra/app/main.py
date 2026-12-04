"""FastAPI app: JSON API under /api plus the React UI at /.

The assistant grows in parts (recipe library, recipe search with RAG, cook-along, kitchen timers).
Each part has its own module under app/services and its own /api routes; recipe search is one
part of the app, not the whole app.

Everyone signs in (Firebase: Google or mobile OTP). A person sees the shared library plus their own
private recipes; when uploading they choose to share with everyone or keep it to themselves.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.config import FRONTEND_DIST, Settings, get_settings
from app.models import PublicRecipe, Recipe, diet_group
from app.services.auth import Authenticator, AuthError, User, firebase_verifier
from app.services.libraries import Libraries, Space
from app.services.reader import MAX_UPLOAD_BYTES, SIZE_LIMITS_MB, UnsupportedFile
from app.services.recipe_index import local_embedder
from app.services.saved import SavedRecipes
from app.services.search import search

log = logging.getLogger(__name__)


# Built at startup; tests replace these two to use fakes (no Firebase, no AI, no model download).
def make_authenticator(settings: Settings) -> Authenticator:
    return Authenticator(firebase_verifier(settings.firebase_project_id) if settings.firebase_project_id else None)


def make_libraries(settings: Settings) -> Libraries:
    return Libraries(settings.recipes_dir, settings.data_dir, local_embedder(settings.data_dir / "models"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.auth = make_authenticator(settings)
    if not app.state.auth.configured:
        log.warning("FIREBASE_PROJECT_ID is not set: nobody can sign in. See the README (Sign-in setup).")
    libraries = make_libraries(settings)
    app.state.libraries = libraries
    app.state.saved = SavedRecipes(libraries.data_root)
    app.state.uploads = {}
    app.state.tasks = set()
    # Load the search model and index the shared recipes in the background, so the first search is quick.
    shared = libraries.shared
    _keep(app, asyncio.create_task(asyncio.to_thread(shared.index.sync, shared.library.list_recipes())))
    # Files can still be added straight into the recipes folders on the server; the watcher picks them up.
    watcher = asyncio.create_task(libraries.watch(settings.scan_seconds))
    log.info("Watching %s for recipe files (every %ss)", settings.recipes_dir, settings.scan_seconds)
    yield
    watcher.cancel()
    for task in list(app.state.tasks):
        task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await watcher


def _keep(app: FastAPI, task: asyncio.Task) -> None:
    app.state.tasks.add(task)   # keep a reference until it finishes
    task.add_done_callback(app.state.tasks.discard)


app = FastAPI(title="BhojanaMitra", lifespan=lifespan)


# ---------- sign-in ----------
# Errors carry a reason code; the React app decides what to say.

def current_user(request: Request) -> User:
    authenticator: Authenticator = request.app.state.auth
    if not authenticator.configured:
        raise HTTPException(503, {"reason": "sign_in_unavailable"})
    header = request.headers.get("Authorization", "")
    token = header.removeprefix("Bearer ").strip() if header.startswith("Bearer ") else ""
    if not token:
        raise HTTPException(401, {"reason": "not_signed_in"})
    try:
        return authenticator.user_for(token)
    except AuthError as exc:
        log.info("Rejected sign-in token: %s", exc)
        raise HTTPException(401, {"reason": "not_signed_in"}) from exc


def _libraries(request: Request) -> Libraries:
    return request.app.state.libraries


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "app": "BhojanaMitra"}


@app.get("/api/me")
def me(user: User = Depends(current_user)) -> dict:
    return {"name": user.name, "email": user.email, "phone": user.phone}


# ---------- recipes ----------
# Recipes are returned without internal details (source file, AI model, who uploaded what), plus:
#   library: "shared" (everyone sees it) or "mine" (only you)
#   added_by_me: whether you added it (for shared recipes, whether you shared it)
#   saved: a shared recipe you saved to My recipes

def _library_name(space: Space) -> str:
    return "shared" if space.is_shared else "mine"


def _saved_ids(request: Request, user: User) -> set[str]:
    return request.app.state.saved.ids(user.uid)


def _public(recipe: Recipe, space: Space, user: User, saved_ids: set[str]) -> dict:
    data = PublicRecipe.model_validate(recipe, from_attributes=True).model_dump()
    added_by_me = (not space.is_shared) or space.library.uploaded_by(recipe.source_file) == user.uid
    saved = space.is_shared and recipe.id in saved_ids
    return data | {"library": _library_name(space), "added_by_me": added_by_me, "saved": saved}


RECIPE_SCOPES = ("mine", "all")


@app.get("/api/recipes")
def list_recipes(request: Request, scope: str = "mine", user: User = Depends(current_user)) -> list[dict]:
    """scope=mine (default): My recipes - what you uploaded (private, or shared by you) and shared
    recipes you saved.  scope=all: everything you can see (the shared library plus your own), for
    browsing and saving."""
    if scope not in RECIPE_SCOPES:
        raise HTTPException(400, {"reason": "bad_scope"})
    saved_ids = _saved_ids(request, user)
    recipes = [_public(r, space, user, saved_ids) for space in _libraries(request).visible_to(user.uid)
               for r in space.library.list_recipes()]
    if scope == "mine":
        recipes = [r for r in recipes if r["added_by_me"] or r["saved"]]
    return sorted(recipes, key=lambda r: r["title"].lower())


@app.get("/api/recipes/{library}/{recipe_id}")
def get_recipe(library: str, recipe_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    for space in _libraries(request).visible_to(user.uid):
        if _library_name(space) == library:
            recipe = space.library.get_recipe(recipe_id)
            if recipe:
                return _public(recipe, space, user, _saved_ids(request, user))
    raise HTTPException(404, {"reason": "not_found"})


def _set_saved(request: Request, recipe_id: str, user: User, saved: bool) -> dict:
    shared = _libraries(request).shared
    recipe = shared.library.get_recipe(recipe_id)
    if recipe is None:   # only shared recipes can be saved; your own are in My recipes already
        raise HTTPException(404, {"reason": "not_found"})
    request.app.state.saved.set(user.uid, recipe_id, saved)
    return _public(recipe, shared, user, _saved_ids(request, user))


@app.put("/api/saved/{recipe_id}")
def save_recipe(recipe_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """Save a shared-library recipe to My recipes. Returns the recipe."""
    return _set_saved(request, recipe_id, user, True)


@app.delete("/api/saved/{recipe_id}")
def unsave_recipe(recipe_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """Remove a saved shared recipe from My recipes (it stays in the shared library). Returns the recipe."""
    return _set_saved(request, recipe_id, user, False)


# ---------- search ----------

MAX_SEARCH_TERMS = 30
DIET_FILTERS = ("veg", "non-veg")


@app.get("/api/search")
def search_recipes(request: Request, terms: list[str] = Query(default=[]), diet: str | None = None,
                   user: User = Depends(current_user)) -> dict:
    """One search box over the shared library and your own recipes: a dish name, your ingredients,
    or an idea. ?terms=tomato rice  or ?terms=tomato&terms=onion.
    diet=veg (veg, vegan) or diet=non-veg (meat, fish, egg) suggests only those; recipes whose diet
    is unknown are left out when filtering.
    Returns {mode: dish|ingredients|similar|none, results: [{recipe, matched, have, missing, checked, can_make}]}."""
    if diet is not None and diet not in DIET_FILTERS:
        raise HTTPException(400, {"reason": "bad_diet"})
    terms = [t[:80] for t in terms[:MAX_SEARCH_TERMS]]
    spaces = _libraries(request).visible_to(user.uid)
    # The same id can exist in both libraries, so search works on "<library>:<id>" keys.
    keyed: dict[str, tuple[Space, Recipe]] = {}
    for space in spaces:
        for recipe in space.library.list_recipes():
            if diet is None or diet_group(recipe.diet) == diet:
                keyed[f"{space.key}:{recipe.id}"] = (space, recipe)
    candidates = [recipe.model_copy(update={"id": key}) for key, (_, recipe) in keyed.items()]

    def similarity(query: str) -> dict[str, float]:
        scores = {}
        for space in spaces:
            recipes = space.library.list_recipes()
            for recipe_id, score in space.index.similarities(query, recipes).items():
                scores[f"{space.key}:{recipe_id}"] = score
        return scores

    outcome = search(candidates, terms, similarity=similarity)
    saved_ids = _saved_ids(request, user)
    results = []
    for r in outcome.results:
        space, recipe = keyed[r.recipe.id]
        results.append({"recipe": _public(recipe, space, user, saved_ids),"matched": r.matched_terms, "have": r.have,
                        "missing": r.missing, "checked": r.checked, "can_make": r.can_make})
    return {"mode": outcome.mode, "results": results}


# ---------- uploads ----------
# The API returns status and reason codes only; the React UI decides what to say. Where files are
# stored, which AI read them and raw AI errors stay on the server (they're in the log).
#
# Upload view: {id, status, reason, limit_mb, recipes, library}
#   status: reading | added | no_recipe | failed | rejected
#   reason (failed/rejected): read_failed | unsupported_type | empty | too_big (+ limit_mb) | too_many_files

MAX_FILES_PER_UPLOAD = 20
VISIBILITIES = ("private", "shared")


@dataclass
class UploadRecord:
    space: Space
    name: str          # file name inside that library's folder
    uid: str           # who uploaded it; only they can see its progress


@app.get("/api/uploads/rules")
def upload_rules() -> dict:
    """What the UI may upload, so it can check files before sending them."""
    return {"types": SIZE_LIMITS_MB, "max_files": MAX_FILES_PER_UPLOAD, "visibility": list(VISIBILITIES)}


def _upload(request: Request, upload_id: str, user: User) -> UploadRecord:
    record = request.app.state.uploads.get(upload_id)
    if record is None or record.uid != user.uid:
        raise HTTPException(404, {"reason": "not_found"})
    return record


def _start_conversion(request: Request, upload: UploadRecord, retry: bool = False) -> None:
    _keep(request.app, asyncio.create_task(upload.space.library.convert_now(upload.name, retry_failed=retry)))


def _upload_view(upload_id: str, upload: UploadRecord) -> dict:
    library = upload.space.library
    state, record = library.file_state(upload.name)
    view = {"id": upload_id, "status": state, "reason": None, "limit_mb": None, "recipes": [],
            "library": _library_name(upload.space)}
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
async def upload_recipes(request: Request, files: list[UploadFile] = File(...),
                         visibility: str = Form("private"), user: User = Depends(current_user)) -> list[dict]:
    """Save uploaded recipe files and start reading them. visibility: "private" (only you) or
    "shared" (everyone). Each file gets its own result."""
    if visibility not in VISIBILITIES:
        raise HTTPException(400, {"reason": "bad_visibility"})
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(400, {"reason": "too_many_files", "max_files": MAX_FILES_PER_UPLOAD})
    space = _libraries(request).for_upload(user.uid, visibility)
    results = []
    for file in files:
        file_name = Path(file.filename or "recipe").name
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        try:
            name = space.library.save_upload(file_name, data, uploaded_by=user.uid)
        except UnsupportedFile as exc:
            results.append(_rejected(file_name, exc.reason, exc.limit_mb))
            continue
        upload_id = uuid.uuid4().hex
        upload = UploadRecord(space, name, user.uid)
        request.app.state.uploads[upload_id] = upload
        _start_conversion(request, upload)
        results.append({**_upload_view(upload_id, upload), "file_name": file_name})
    return results


@app.get("/api/uploads/{upload_id}")
def upload_status(upload_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    return _upload_view(upload_id, _upload(request, upload_id, user))


@app.post("/api/uploads/{upload_id}/retry")
async def retry_upload(upload_id: str, request: Request,   # async: it starts a task on the event loop
                       user: User = Depends(current_user)) -> dict:
    upload = _upload(request, upload_id, user)
    upload.space.library.pending.add(upload.name)   # shows as "reading" straight away
    _start_conversion(request, upload, retry=True)
    return _upload_view(upload_id, upload)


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
