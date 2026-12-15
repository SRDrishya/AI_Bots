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
from itertools import zip_longest
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.config import FRONTEND_DIST, Settings, get_settings

from app.models import PublicRecipe, Recipe, diet_group
from app.services import ai
from app.services.ask import (ANSWER_MIN, MAX_SUGGESTED, Candidate, Reply, best_answer, mentioned, scaled_reply,
                              suggestion_terms, without_dish_name)
from app.services.auth import Authenticator, AuthError, User, firebase_verifier
from app.services.cooking import MAX_PEOPLE, MAX_TIMERS, CookingStore, CookSession, CookTimer, cook_plan
from app.services.chats import Chat, ChatMessage, ChatStore, RecipeRef, new_chat, now
from app.services.errors import AIError
from app.services.faq import GENERIC, Knowledge, TipWriter, ai_tip_writer, fact_qas, fill_tips
from app.services.learning import Answerer, ReviewQueue, ai_new_answer, base_id, same_question
from app.services.libraries import Libraries, Space
from app.services.reader import MAX_UPLOAD_BYTES, SIZE_LIMITS_MB, UnsupportedFile
from app.services.recipe_index import VectorIndex, local_embedder
from app.services.saved import SavedRecipes
from app.services.images import BadPhoto, PhotoSearchError, Signer, fetch_photo, search_photos, search_photos_for, to_webp
from app.services.side_dishes import DishWriter, SideDishes, ai_dish_writer, is_ai_written, match_dish
from app.services.search import SearchOutcome, search

log = logging.getLogger(__name__)


# Built at startup; tests replace these to use fakes (no Firebase, no AI, no model download).
def make_authenticator(settings: Settings) -> Authenticator:
    return Authenticator(firebase_verifier(settings.firebase_project_id) if settings.firebase_project_id else None)


def make_libraries(settings: Settings) -> Libraries:
    return Libraries(settings.recipes_dir, settings.data_dir, local_embedder(settings.data_dir / "models"),
                     media_root=settings.media_dir)



def make_answerer(settings: Settings) -> Answerer | None:
    """Answers new questions (no stored answer yet) with Gemini only, so it stays in the free
    allowance; None without a Gemini key. Tests use a fake."""
    return ai_new_answer if "gemini" in ai.providers() else None


def make_dish_writer(settings: Settings) -> DishWriter | None:
    """Writes recipes for side dishes that aren't in the collection (Gemini only); None without a
    Gemini key. Tests use a fake."""
    return ai_dish_writer if "gemini" in ai.providers() else None


def make_tip_writer(settings: Settings) -> TipWriter | None:
    """Writes each recipe's tips once, in the background, with Gemini only (its free allowance);
    None without a Gemini key. Tests use a fake."""
    return ai_tip_writer if "gemini" in ai.providers() else None


async def _tip_loop(app: FastAPI, writer: TipWriter, interval: float) -> None:
    """Forever: give recipes without tips for their current version some tips, one at a time."""
    while True:
        await asyncio.sleep(interval)
        try:
            spaces = app.state.libraries.all_spaces()
            banks = [(s.library.list_recipes(), s.faq.tips) for s in spaces]
            await fill_tips(banks, writer)
            await app.state.side_dishes.fill_missing(banks)   # side dishes not in the collection yet
        except Exception:   # never let the loop die
            log.exception("Writing recipe tips failed")


def _warm_up(libraries: Libraries, knowledge: Knowledge) -> None:
    """Load the search model and index the shared recipes and Q&A, so the first question is quick."""
    shared = libraries.shared
    recipes = shared.library.list_recipes()
    shared.index.sync(recipes)
    shared.faq.scores("warm up", shared.faq.qas(recipes))
    knowledge.index.sync_documents({qa.id: qa.document for qa in knowledge.qas()})


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.uploads = {}
    app.state.tasks = set()
    app.state.auth = make_authenticator(settings)
    if not app.state.auth.configured:
        log.warning("FIREBASE_PROJECT_ID is not set: nobody can sign in. See the README (Sign-in setup).")
    libraries = make_libraries(settings)
    app.state.libraries = libraries
    app.state.saved = SavedRecipes(libraries.data_root)
    app.state.chats = ChatStore(libraries.data_root)
    app.state.cooking = CookingStore(libraries.data_root)
    shared_faq = libraries.shared.faq
    app.state.knowledge = Knowledge(settings.knowledge_dir,
                                    VectorIndex(libraries.data_root / "knowledge" / "qa_index.json", libraries.embed),
                                    learned=shared_faq.learned, wordings=shared_faq.wordings)
    app.state.review = ReviewQueue(libraries.data_root / "shared" / "review.json")
    app.state.signer = Signer(libraries.data_root / ".image_secret")
    app.state.side_dishes = SideDishes(libraries.shared.library, libraries.data_root / "shared" / "side_dishes.json",
                                       make_dish_writer(settings))
    app.state.answerer = make_answerer(settings)
    app.state.admins = settings.admins
    tip_writer = make_tip_writer(settings)
    if tip_writer:
        _keep(app, asyncio.create_task(_tip_loop(app, tip_writer, settings.tip_seconds)))
    else:
        log.warning("No GEMINI_API_KEY: recipes get no extra tips for Ask (facts and the knowledge files still work)")
    # Load the search model and index the shared recipes in the background, so the first search is quick.
    _keep(app, asyncio.create_task(asyncio.to_thread(_warm_up, libraries, app.state.knowledge)))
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


def _is_admin(request: Request, user: User) -> bool:
    admins = request.app.state.admins
    return bool((user.email and user.email.lower() in admins) or (user.phone and user.phone in admins))


def current_admin(request: Request, user: User = Depends(current_user)) -> User:
    if not _is_admin(request, user):
        raise HTTPException(403, {"reason": "not_admin"})
    return user


@app.get("/api/me")
def me(request: Request, user: User = Depends(current_user)) -> dict:
    return {"name": user.name, "email": user.email, "phone": user.phone, "is_admin": _is_admin(request, user)}


# ---------- recipes ----------
# Recipes are returned without internal details (source file, AI model, who uploaded what), plus:
#   library: "shared" (everyone sees it) or "mine" (only you)
#   added_by_me: whether you added it (for shared recipes, whether you shared it)
#   saved: a shared recipe you saved to My recipes

def _library_name(space: Space) -> str:
    return "shared" if space.is_shared else "mine"


def _saved_ids(request: Request, user: User) -> set[str]:
    return request.app.state.saved.ids(user.uid)


def _public(request: Request, recipe: Recipe, space: Space, user: User, saved_ids: set[str]) -> dict:
    data = PublicRecipe.model_validate(recipe, from_attributes=True).model_dump()
    added_by_me = (not space.is_shared) or space.library.uploaded_by(recipe.source_file) == user.uid
    saved = space.is_shared and recipe.id in saved_ids
    ai_written = space.is_shared and is_ai_written(recipe)
    return data | {"library": _library_name(space), "added_by_me": added_by_me, "saved": saved,
                   "ai_written": ai_written, "image": _image(request, space, recipe),
                   "can_change_image": _can_change_image(request, space, recipe, user)}


def _image(request: Request, space: Space, recipe: Recipe) -> dict | None:
    """{url, source: openverse | photo, credit: {text, url} | null} for the recipe's picture, or None
    (the page draws a placeholder)."""
    entry = space.images.entry(recipe.id)
    if entry is None:
        return None
    path = f"{space.key}/{entry['file']}"
    return {"url": f"/media/{path}?sig={request.app.state.signer.sign(path)}", "source": entry["source"],
            "credit": entry.get("credit")}


def _can_change_image(request: Request, space: Space, recipe: Recipe, user: User) -> bool:
    """Your own recipes; shared ones you uploaded; any shared recipe for admins."""
    if not space.is_shared:
        return True
    if _is_admin(request, user):
        return True
    return not is_ai_written(recipe) and space.library.uploaded_by(recipe.source_file) == user.uid


RECIPE_SCOPES = ("mine", "all")


@app.get("/api/recipes")
def list_recipes(request: Request, scope: str = "mine", user: User = Depends(current_user)) -> list[dict]:
    """scope=mine (default): My recipes - what you uploaded (private, or shared by you) and shared
    recipes you saved.  scope=all: everything you can see (the shared library plus your own), for
    browsing and saving."""
    if scope not in RECIPE_SCOPES:
        raise HTTPException(400, {"reason": "bad_scope"})
    saved_ids = _saved_ids(request, user)
    recipes = [_public(request, r, space, user, saved_ids) for space in _libraries(request).visible_to(user.uid)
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
                return _public(request, recipe, space, user, _saved_ids(request, user))
    raise HTTPException(404, {"reason": "not_found"})


def _set_saved(request: Request, recipe_id: str, user: User, saved: bool) -> dict:
    shared = _libraries(request).shared
    recipe = shared.library.get_recipe(recipe_id)
    if recipe is None:   # only shared recipes can be saved; your own are in My recipes already
        raise HTTPException(404, {"reason": "not_found"})
    request.app.state.saved.set(user.uid, recipe_id, saved)
    return _public(request, recipe, shared, user, _saved_ids(request, user))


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


def _search(spaces: list[Space], terms: list[str], diet: str | None) -> tuple[SearchOutcome, dict]:
    """Search the given libraries. -> (outcome, {"<library key>:<id>": (space, recipe)}): results
    carry those keys as recipe ids, because the same id can exist in both libraries."""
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

    return search(candidates, terms, similarity=similarity), keyed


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
    outcome, keyed = _search(_libraries(request).visible_to(user.uid), terms, diet)
    saved_ids = _saved_ids(request, user)
    results = []
    for r in outcome.results:
        space, recipe = keyed[r.recipe.id]
        results.append({"recipe": _public(request, recipe, space, user, saved_ids),"matched": r.matched_terms, "have": r.have,
                        "missing": r.missing, "checked": r.checked, "can_make": r.can_make})
    return {"mode": outcome.mode, "results": results}


# ---------- goes well with ----------
# Side dishes for a recipe (named by AI with its tips), linked to their recipes. A dish that isn't in
# the collection is written by AI and added to the shared library (side_dishes.py).

class SideDish(BaseModel):
    name: str


def _goes_with(spaces: list[Space], space: Space, recipe: Recipe) -> list[tuple[str, tuple[Space, Recipe] | None]]:
    names = space.faq.tips.goes_with(recipe.id)
    found = []
    for name in names:
        match = None
        for candidate in spaces:   # the shared library first, then your own
            hit = match_dish(name, [r for r in candidate.library.list_recipes() if r.id != recipe.id or candidate is not space])
            if hit:
                match = (candidate, hit)
                break
        found.append((name, match))
    return found


@app.get("/api/recipes/{library}/{recipe_id}/goes-with")
def goes_with(library: str, recipe_id: str, request: Request, user: User = Depends(current_user)) -> list[dict]:
    """[{name, recipe: {library, id, title} | null, can_write}]: can_write = no recipe yet, but one
    can be written now (POST)."""
    spaces = _libraries(request).visible_to(user.uid)
    space = _space_named(spaces, library)
    recipe = space.library.get_recipe(recipe_id) if space else None
    if recipe is None:
        raise HTTPException(404, {"reason": "not_found"})
    side_dishes: SideDishes = request.app.state.side_dishes
    return [{"name": name, "recipe": {"library": _library_name(m[0]), "id": m[1].id, "title": m[1].title} if m else None,
             "can_write": m is None and side_dishes.can_write(name)}
            for name, m in _goes_with(spaces, space, recipe)]


@app.post("/api/recipes/{library}/{recipe_id}/goes-with")
async def write_side_dish(library: str, recipe_id: str, body: SideDish, request: Request,
                          user: User = Depends(current_user)) -> dict:
    """Open a side dish of this recipe: its recipe, written by AI first if it isn't in the collection.
    Only dishes this recipe lists can be asked for. Reason codes: not_found | cannot_write_now."""
    spaces = _libraries(request).visible_to(user.uid)
    space = _space_named(spaces, library)
    recipe = space.library.get_recipe(recipe_id) if space else None
    if recipe is None:
        raise HTTPException(404, {"reason": "not_found"})
    pairs = dict(_goes_with(spaces, space, recipe))
    if body.name not in pairs:
        raise HTTPException(404, {"reason": "not_found"})
    if pairs[body.name]:
        found_space, found = pairs[body.name]
        return _public(request, found, found_space, user, _saved_ids(request, user))
    written = await request.app.state.side_dishes.ensure(body.name, recipe)
    if written is None:
        raise HTTPException(503, {"reason": "cannot_write_now"})
    shared = _libraries(request).shared
    _keep(request.app, asyncio.create_task(asyncio.to_thread(shared.index.sync, shared.library.list_recipes())))
    return _public(request, written, shared, user, _saved_ids(request, user))


# ---------- cook along and kitchen timers ----------
# The recipe ready to cook for N people, and each person's cooking session and timers, saved on
# their account so they can carry on on another device.

@app.get("/api/recipes/{library}/{recipe_id}/cook")
def cook_recipe(library: str, recipe_id: str, request: Request, people: int | None = Query(default=None, ge=1, le=MAX_PEOPLE),
                user: User = Depends(current_user)) -> dict:
    """{servings, people, scaled, ingredients: [{name, quantity, unit, note, optional, to_taste}],
    steps: [{text, timer_minutes, ingredients: [ingredient indexes]}]}"""
    recipe = _find_recipe(_libraries(request).visible_to(user.uid), library, recipe_id)
    if recipe is None:
        raise HTTPException(404, {"reason": "not_found"})
    return cook_plan(recipe, people)


def _cooking(request: Request) -> CookingStore:
    return request.app.state.cooking


@app.get("/api/cooking")
def get_cooking(request: Request, user: User = Depends(current_user)) -> dict | None:
    """Your unfinished cooking session (from the last two days), or null."""
    session = _cooking(request).session(user.uid)
    if session and _find_recipe(_libraries(request).visible_to(user.uid), session.library, session.recipe_id) is None:
        return None   # the recipe is gone
    return session.model_dump() if session else None


@app.put("/api/cooking")
def save_cooking(body: CookSession, request: Request, user: User = Depends(current_user)) -> dict:
    recipe = _find_recipe(_libraries(request).visible_to(user.uid), body.library, body.recipe_id)
    if recipe is None:
        raise HTTPException(404, {"reason": "not_found"})
    body.title = recipe.title
    return _cooking(request).save_session(user.uid, body).model_dump()


@app.delete("/api/cooking")
def end_cooking(request: Request, user: User = Depends(current_user)) -> dict:
    _cooking(request).end_session(user.uid)
    return {"ended": True}


@app.get("/api/timers")
def get_timers(request: Request, user: User = Depends(current_user)) -> list[dict]:
    return [t.model_dump() for t in _cooking(request).timers(user.uid)]


@app.put("/api/timers")
def save_timers(body: list[CookTimer], request: Request, user: User = Depends(current_user)) -> list[dict]:
    """All your kitchen timers (the page sends the whole list after each change)."""
    if len(body) > MAX_TIMERS:
        raise HTTPException(400, {"reason": "too_many_timers", "max": MAX_TIMERS})
    return [t.model_dump() for t in _cooking(request).save_timers(user.uid, body)]


# ---------- ask about recipes ----------
# Answers come from ready-made questions and answers (app/services/faq.py) found with the local
# search model; no AI runs while someone waits. POST /api/ask answers one question and returns the
# whole chat; chats are saved per person (data/users/<uid>/chats.json). Errors are reason codes:
#   empty_question | question_too_long | bad_diet | not_found (chat or recipe)

MAX_QUESTION_CHARS = 500
SUGGESTIONS = 5


class RecipeKey(BaseModel):
    library: str
    id: str


class AskRequest(BaseModel):
    question: str
    chat_id: str | None = None       # continue this chat
    recipe: RecipeKey | None = None  # ask about this recipe (continues its chat if there is one)
    diet: str | None = None          # general questions: only use veg / non-veg recipes


def _chats(request: Request) -> ChatStore:
    return request.app.state.chats


def _space_named(spaces: list[Space], library: str) -> Space | None:
    return next((s for s in spaces if _library_name(s) == library), None)


def _find_recipe(spaces: list[Space], library: str, recipe_id: str) -> Recipe | None:
    space = _space_named(spaces, library)
    return space.library.get_recipe(recipe_id) if space else None


def _ref(library: str, recipe: Recipe) -> RecipeRef:
    return RecipeRef(library=library, id=recipe.id, title=recipe.title)


def _answer(spaces: list[Space], knowledge: Knowledge, question: str, chat: Chat, diet: str | None) -> Reply:
    """Works out the reply: scaling for N people, recipe ideas, else the closest stored answer."""
    if chat.recipe:   # about one recipe: its own Q&A plus general kitchen knowledge
        key = (chat.recipe.library, chat.recipe.id)
        space = _space_named(spaces, chat.recipe.library)
        recipe = space.library.get_recipe(chat.recipe.id) if space else None
        focus = [(space, recipe)] if space and recipe else []
        pool = [(space, lambda r: r.id == recipe.id)] if focus else []
    else:
        allowed = lambda r: diet is None or diet_group(r.diet) == diet   # noqa: E731
        named = [(s, r) for s in spaces for r in mentioned(question, s.library.list_recipes()) if allowed(r)]
        if named:
            focus = named
        else:   # a follow-up: the recipe the last answer was about
            earlier = [m for m in chat.messages if m.role == "assistant" and len(m.recipes) == 1]
            last = earlier[-1].recipes[0] if earlier else None
            space = _space_named(spaces, last.library) if last else None
            recipe = space.library.get_recipe(last.id) if space else None
            focus = [(space, recipe)] if recipe else []
        terms = suggestion_terms(question)
        if terms:
            outcome, keyed = _search(spaces, terms, diet)
            found = [keyed[r.recipe.id] for r in outcome.results[:MAX_SUGGESTED]]
            if found:
                return Reply("suggest", recipe_keys=[(_library_name(s), r.id) for s, r in found])
        pool = [(s, allowed) for s in spaces]

    first = focus[0] if focus else None
    scaled = scaled_reply(question, first[1] if first else None,
                          (_library_name(first[0]), first[1].id) if first else None)
    if scaled:
        return scaled

    # Several recipes named: their questions count a little extra (one recipe is handled just below).
    context = {(_library_name(s), r.id) for s, r in focus} if len(focus) > 1 else set()
    # One recipe being talked about (open, named, or the last answer's): compare its questions with
    # the dish name as "it" on both sides. "What to serve with tomato rice?" then matches "What side
    # dishes go well with it?", instead of every Tomato Rice question looking alike because of the name.
    talked_about = {(_library_name(s), r.id) for s, r in focus} if len(focus) == 1 else set()
    as_it = without_dish_name(question, focus[0][1].title) if talked_about else question

    candidates: list[Candidate] = []
    scores: dict[int, float] = {}
    for space, keep in pool:
        recipes = space.library.list_recipes()
        all_qas = space.faq.qas(recipes)   # the whole library, so its stored index stays complete
        found = space.faq.scores(question, all_qas)
        found_as_it = space.faq.scores(as_it, all_qas) if as_it != question else found
        wanted = {r.id for r in recipes if keep(r)}
        library = _library_name(space)
        for qa in all_qas:
            if qa.recipe_id not in wanted or qa.id not in found:
                continue
            if space.faq.wordings.blocked(base_id(qa.id), question):   # someone said 👎 to this match
                continue
            score = found[qa.id]
            if (library, qa.recipe_id) in talked_about and qa.id + GENERIC in found_as_it:
                score = found_as_it[qa.id + GENERIC]
            scores[len(candidates)] = score
            candidates.append(Candidate(qa, (library, qa.recipe_id), store=library))

    general = knowledge.qas()
    found = knowledge.index.scores(question, {qa.id: qa.document for qa in general}, symmetric=True)
    for qa in general:
        if qa.id in found and not knowledge.wordings.blocked(base_id(qa.id), question):
            scores[len(candidates)] = found[qa.id]
            candidates.append(Candidate(qa))
    reply = best_answer(candidates, scores, context)
    if len(focus) == 1:
        reply.about = (_library_name(focus[0][0]), focus[0][1].id)
    return reply


@app.post("/api/ask")
async def ask(body: AskRequest, request: Request, user: User = Depends(current_user)) -> dict:
    """Ask a cooking question, about one recipe or in general. Returns the chat with the new answer."""
    question = " ".join(body.question.split())
    if not question:
        raise HTTPException(400, {"reason": "empty_question"})
    if len(question) > MAX_QUESTION_CHARS:
        raise HTTPException(400, {"reason": "question_too_long", "max_chars": MAX_QUESTION_CHARS})
    if body.diet is not None and body.diet not in DIET_FILTERS:
        raise HTTPException(400, {"reason": "bad_diet"})
    store = _chats(request)
    spaces = _libraries(request).visible_to(user.uid)

    if body.chat_id:
        chat = store.get(user.uid, body.chat_id)
        if chat is None:
            raise HTTPException(404, {"reason": "not_found"})
    elif body.recipe:
        recipe = _find_recipe(spaces, body.recipe.library, body.recipe.id)
        if recipe is None:
            raise HTTPException(404, {"reason": "not_found"})
        chat = store.for_recipe(user.uid, body.recipe.library, body.recipe.id) or \
            new_chat(question, _ref(body.recipe.library, recipe))
    else:
        chat = new_chat(question, None)

    if chat.recipe:
        recipe = _find_recipe(spaces, chat.recipe.library, chat.recipe.id)
        if recipe is None:   # it was deleted since
            raise HTTPException(404, {"reason": "not_found"})
        chat.recipe = _ref(chat.recipe.library, recipe)   # pick up a changed title

    reply = await asyncio.to_thread(_answer, spaces, request.app.state.knowledge, question, chat, body.diet)
    if reply.kind == "unanswered":
        reply = await _new_answer(request, user, spaces, question, reply)
    found = [(library, _find_recipe(spaces, library, recipe_id)) for library, recipe_id in reply.recipe_keys]
    recipes = [_ref(library, recipe) for library, recipe in found if recipe]
    chat.messages.append(ChatMessage(role="user", text=question, at=now()))
    chat.messages.append(ChatMessage(role="assistant", kind=reply.kind, text=reply.text,
                                     matched_question=reply.matched_question, recipes=recipes,
                                     related=reply.related, qa_ref=reply.qa_ref, review_id=reply.review_id,
                                     at=now()))
    return store.save(user.uid, chat).model_dump()


async def _new_answer(request: Request, user: User, spaces: list[Space], question: str, unanswered: Reply) -> Reply:
    """No stored answer: answer with AI (Gemini only) and learn from it.
      - about a private recipe: kept in that person's own learned Q&A straight away;
      - otherwise: put on the review list (an admin approves it before everyone gets it). The same
        question asked again before review gets the same answer, without asking the AI again.
    Without AI (no key, busy, allowance used up) the question still goes on the review list, for the
    admin to answer. Off-topic questions are declined and not kept."""
    library, recipe_id = unanswered.about or (None, None)
    space = _space_named(spaces, library) if library else None
    recipe = space.library.get_recipe(recipe_id) if space else None
    private = bool(recipe and not space.is_shared)
    keys = [(library, recipe.id)] if recipe else []
    review: ReviewQueue = request.app.state.review

    if not private:
        earlier = await asyncio.to_thread(review.find, question, recipe.id if recipe else None,
                                          _libraries(request).embed, ANSWER_MIN)
        if earlier and earlier["status"] == "pending":
            review.asked_again(earlier["id"])
            if earlier["answer"]:
                return Reply("ai", earlier["answer"], recipe_keys=keys, review_id=earlier["id"])
            return unanswered
        if earlier:   # rejected before: answered again below, but not put back on the list
            review = None

    answerer: Answerer | None = request.app.state.answerer
    result = None
    if answerer:
        try:
            result = await answerer(question, recipe)
        except AIError as exc:
            log.warning("Couldn't answer a new question with AI: %s", exc)   # the page only gets a kind
    if result is not None and not result.on_topic:
        return Reply("off_topic")
    answer = result.answer.strip() if result and result.answer.strip() else None
    faq_question = (result.faq_question.strip() if result else "") or question
    if private:
        if answer:
            space.faq.learned.add(faq_question, answer, recipe.id)
            return Reply("ai", answer, recipe_keys=keys)
        return unanswered
    item = review.add(faq_question, question, answer, recipe) if review else None
    if answer:
        return Reply("ai", answer, recipe_keys=keys, review_id=item["id"] if item else None)
    return unanswered


class Feedback(BaseModel):
    helpful: bool


@app.post("/api/chats/{chat_id}/messages/{index}/feedback")
def answer_feedback(chat_id: str, index: int, body: Feedback, request: Request,
                    user: User = Depends(current_user)) -> dict:
    """👍 / 👎 on an answer. 👍 on an answer to a differently worded question teaches that wording;
    👎 stops that wording from matching that answer again. Counted on the review list for AI answers."""
    store = _chats(request)
    chat = store.get(user.uid, chat_id)
    if chat is None or not (0 < index < len(chat.messages)) or chat.messages[index].role != "assistant":
        raise HTTPException(404, {"reason": "not_found"})
    message, question = chat.messages[index], chat.messages[index - 1].text or ""
    if message.feedback is None:
        if message.qa_ref:
            spaces = _libraries(request).visible_to(user.uid)
            space = _space_named(spaces, message.qa_ref["store"])
            if space:
                wordings = space.faq.wordings
                if body.helpful and not same_question(question, message.matched_question or ""):
                    wordings.add(message.qa_ref["id"], question)
                elif not body.helpful:
                    wordings.block(message.qa_ref["id"], question)
        if message.review_id:
            request.app.state.review.update(message.review_id, **({"helpful": 1} if body.helpful else {"not_helpful": 1}))
        message.feedback = "up" if body.helpful else "down"
        store.save(user.uid, chat)
    return chat.model_dump()


# ---------- reviewing new questions (admins) ----------
# Admins are listed in ADMINS in .env (emails and/or mobile numbers). Reason code: not_admin.

class Approval(BaseModel):
    question: str
    answer: str


@app.get("/api/admin/review")
def review_list(request: Request, admin: User = Depends(current_admin)) -> list[dict]:
    """New questions waiting for review: most asked first."""
    return request.app.state.review.pending()


@app.post("/api/admin/review/{item_id}/approve")
def approve_question(item_id: str, body: Approval, request: Request, admin: User = Depends(current_admin)) -> dict:
    """Add the (possibly edited) question and answer to the shared Q&A for everyone."""
    review: ReviewQueue = request.app.state.review
    item = review.get(item_id)
    if item is None or item["status"] != "pending":
        raise HTTPException(404, {"reason": "not_found"})
    question, answer = " ".join(body.question.split()), body.answer.strip()
    if not question or not answer:
        raise HTTPException(400, {"reason": "empty_answer"})
    shared = _libraries(request).shared
    recipe_id = item["recipe_id"]
    if recipe_id and shared.library.get_recipe(recipe_id) is None:
        raise HTTPException(409, {"reason": "recipe_gone"})
    learned = shared.faq.learned.add(question, answer, recipe_id)
    review.remove(item_id)
    return learned


@app.post("/api/admin/review/{item_id}/reject")
def reject_question(item_id: str, request: Request, admin: User = Depends(current_admin)) -> dict:
    """Keep it out of the shared Q&A. Asked again later, it's answered but not listed again."""
    if request.app.state.review.update(item_id, status="rejected") is None:
        raise HTTPException(404, {"reason": "not_found"})
    return {"rejected": True}


@app.get("/api/admin/learned")
def learned_list(request: Request, admin: User = Depends(current_admin)) -> list[dict]:
    """Approved questions in the shared Q&A, newest first, with the recipe title."""
    shared = _libraries(request).shared
    items = []
    for item in reversed(shared.faq.learned.read()):
        recipe = shared.library.get_recipe(item["recipe_id"]) if item["recipe_id"] else None
        items.append({**item, "recipe_title": recipe.title if recipe else None})
    return items


@app.get("/api/admin/ai-recipes")
def ai_recipes(request: Request, admin: User = Depends(current_admin)) -> list[dict]:
    """Recipes written by AI for side dishes, newest first."""
    recipes = [r for r in _libraries(request).shared.library.list_recipes() if is_ai_written(r)]
    recipes.sort(key=lambda r: r.converted_at, reverse=True)
    return [{"id": r.id, "title": r.title, "description": r.description, "written_at": r.converted_at}
            for r in recipes]


@app.delete("/api/admin/ai-recipes/{recipe_id}")
async def remove_ai_recipe(recipe_id: str, request: Request, admin: User = Depends(current_admin)) -> dict:
    """Remove an AI-written recipe; that dish won't be written again."""
    recipe = _libraries(request).shared.library.get_recipe(recipe_id)
    if recipe is None or not is_ai_written(recipe) or not await request.app.state.side_dishes.remove(recipe):
        raise HTTPException(404, {"reason": "not_found"})
    return {"deleted": True}


@app.delete("/api/admin/learned/{item_id}")
def remove_learned(item_id: str, request: Request, admin: User = Depends(current_admin)) -> dict:
    if not _libraries(request).shared.faq.learned.remove(item_id):
        raise HTTPException(404, {"reason": "not_found"})
    return {"deleted": True}


@app.get("/api/ask/questions")
def suggested_questions(request: Request, library: str | None = None, recipe_id: str | None = None,
                        user: User = Depends(current_user)) -> list[str]:
    """A few questions to start with: for one recipe (library + recipe_id), or general ones."""
    if library and recipe_id:
        spaces = _libraries(request).visible_to(user.uid)
        space = _space_named(spaces, library)
        recipe = space.library.get_recipe(recipe_id) if space else None
        if recipe is None:
            raise HTTPException(404, {"reason": "not_found"})
        tips = [qa.question for qa in space.faq.tips.qas(recipe) if qa.id.endswith(".0")]
        facts = {qa.id.split("#", 1)[1]: qa.question for qa in fact_qas(recipe)}
        picks = [*tips[:2], facts.get("time"), f"Can I make {recipe.title} for 6 people?", *tips[2:3],
                 facts.get("diet"), facts.get("ingredients")]
        return [q for q in dict.fromkeys(picks) if q][:SUGGESTIONS]
    # General: the first wording of each question, taking turns between the knowledge files.
    files: dict[str, list[str]] = {}
    for qa in request.app.state.knowledge.qas():
        if qa.id.endswith(".0"):
            files.setdefault(qa.id.split("#", 1)[0], []).append(qa.question)
    mixed = [q for group in zip_longest(*files.values()) for q in group if q]
    return mixed[:SUGGESTIONS]


@app.get("/api/chats")
def list_chats(request: Request, user: User = Depends(current_user)) -> list[dict]:
    """Your saved chats, most recent first (without their messages)."""
    return [chat.summary() for chat in _chats(request).all(user.uid)]


@app.get("/api/chats/for-recipe/{library}/{recipe_id}")
def recipe_chat(library: str, recipe_id: str, request: Request, user: User = Depends(current_user)) -> dict | None:
    """Your chat about one recipe, or null if you haven't asked about it yet."""
    chat = _chats(request).for_recipe(user.uid, library, recipe_id)
    return chat.model_dump() if chat else None


@app.get("/api/chats/{chat_id}")
def get_chat(chat_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    chat = _chats(request).get(user.uid, chat_id)
    if chat is None:
        raise HTTPException(404, {"reason": "not_found"})
    return chat.model_dump()


@app.delete("/api/chats/{chat_id}")
def delete_chat(chat_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    if not _chats(request).delete(user.uid, chat_id):
        raise HTTPException(404, {"reason": "not_found"})
    return {"deleted": True}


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


# ---------- recipe pictures ----------

def _image_store(request: Request, key: str):
    libraries = _libraries(request)
    if key == "shared":
        return libraries.shared.images
    uid = key.removeprefix("users/")
    if key.startswith("users/") and "/" not in uid:
        try:
            space = libraries.private(uid)
        except ValueError:
            return None
        return space.images if space else None
    return None


@app.get("/media/{path:path}", include_in_schema=False)
def recipe_picture(path: str, request: Request, sig: str = "") -> FileResponse:
    """A recipe picture, from the signed address the API gave (no sign-in header needed)."""
    key, _, name = path.rpartition("/")
    store = _image_store(request, key) if request.app.state.signer.valid(path, sig) else None
    file = store.path_of(name) if store else None
    if file is None:
        raise HTTPException(404)
    # The name changes whenever the picture does, so browsers can keep it for a long time.
    return FileResponse(file, media_type="image/webp", headers={"Cache-Control": "private, max-age=31536000, immutable"})


def _recipe_for_picture(request: Request, library: str, recipe_id: str, user: User) -> tuple[Space, Recipe]:
    space = _space_named(_libraries(request).visible_to(user.uid), library)
    recipe = space.library.get_recipe(recipe_id) if space else None
    if recipe is None:
        raise HTTPException(404, {"reason": "not_found"})
    if not _can_change_image(request, space, recipe, user):
        raise HTTPException(403, {"reason": "not_allowed"})
    return space, recipe


@app.post("/api/recipes/{library}/{recipe_id}/image")
async def upload_picture(library: str, recipe_id: str, request: Request, file: UploadFile = File(...),
                         user: User = Depends(current_user)) -> dict:
    """Replace the recipe's picture with a real photo (JPEG, PNG or WebP). Returns the recipe.
    Reason codes: not_found | not_allowed | not_an_image | too_big."""
    space, recipe = _recipe_for_picture(request, library, recipe_id, user)
    data = await file.read(8 * 1024 * 1024 + 1)
    try:
        webp = await asyncio.to_thread(to_webp, data)
    except BadPhoto as exc:
        raise HTTPException(400, {"reason": exc.reason}) from exc
    space.images.save(recipe, webp, "photo")
    return _public(request, recipe, space, user, _saved_ids(request, user))


class PhotoPick(BaseModel):
    photo_id: str


@app.get("/api/recipes/{library}/{recipe_id}/photo-search")
async def find_photos(library: str, recipe_id: str, request: Request, q: str = "",
                      user: User = Depends(current_user)) -> dict:
    """Openly licensed photos for this recipe (Openverse), searched by its name or `q`.
    -> {query, results: [{id, title, thumbnail, credit, width, height}]}. Reason: photo_search_failed."""
    _, recipe = _recipe_for_picture(request, library, recipe_id, user)
    query = " ".join(q.split())[:100]
    try:
        if query:
            results = await search_photos(query)
        else:   # the recipe's name, then shorter forms of it until something is found
            query, results = await search_photos_for(recipe.title, search_photos)
    except PhotoSearchError as exc:
        log.warning("Photo search failed: %s", exc)
        raise HTTPException(503, {"reason": "photo_search_failed"}) from exc
    return {"query": query, "results": results}


@app.post("/api/recipes/{library}/{recipe_id}/image/pick")
async def pick_photo(library: str, recipe_id: str, body: PhotoPick, request: Request,
                     user: User = Depends(current_user)) -> dict:
    """Use a photo from the search as the recipe's picture (downloaded once, kept with its credit).
    Returns the recipe. Reason codes: photo_search_failed | not_an_image | too_big."""
    space, recipe = _recipe_for_picture(request, library, recipe_id, user)
    try:
        data, credit = await fetch_photo(body.photo_id)
        webp = await asyncio.to_thread(to_webp, data)
    except PhotoSearchError as exc:
        log.warning("Photo download failed: %s", exc)
        raise HTTPException(503, {"reason": "photo_search_failed"}) from exc
    except BadPhoto as exc:
        raise HTTPException(400, {"reason": exc.reason}) from exc
    space.images.save(recipe, webp, "openverse", credit)
    return _public(request, recipe, space, user, _saved_ids(request, user))


@app.get("/api/admin/photos-needed")
def photos_needed(request: Request, admin: User = Depends(current_admin)) -> list[dict]:
    """Shared recipes without a picture yet (private recipes are for their owners to do)."""
    shared = _libraries(request).shared
    return [{"id": r.id, "title": r.title, "library": "shared"} for r in shared.library.list_recipes()
            if shared.images.entry(r.id) is None]


@app.delete("/api/recipes/{library}/{recipe_id}/image")
def remove_picture(library: str, recipe_id: str, request: Request, user: User = Depends(current_user)) -> dict:
    """Take the picture off (back to a placeholder). Returns the recipe."""
    space, recipe = _recipe_for_picture(request, library, recipe_id, user)
    space.images.remove(recipe.id)
    return _public(request, recipe, space, user, _saved_ids(request, user))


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
