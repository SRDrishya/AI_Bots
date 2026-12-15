"""Cook along and kitchen timers.

  - cook_plan(): a recipe ready to cook for N people: scaled amounts, and for each step the
    ingredients it mentions (matched by name in the step text), so the page can show them per step.
  - Each person's cooking session (which recipe, how many people, which step, what's ticked) and
    their kitchen timers are saved on their account, so they can carry on on another device:
    data/users/<uid>/cooking.json and timers.json.
"""
from __future__ import annotations

import time
from fractions import Fraction
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.models import Recipe
from app.services.auth import UID_PATTERN
from app.services.faq import scale_quantity
from app.services.jsonfile import JsonFile
from app.services.search import normalize

MAX_PEOPLE = 50
SESSION_DAYS = 2          # an unfinished session is offered for this long
MAX_TIMERS = 12


# ---------- the plan for cooking a recipe ----------

def _phrase(text: str) -> str:
    return f" {normalize(text)} "


def step_ingredients(recipe: Recipe) -> list[list[int]]:
    """For each step, the indexes of the ingredients it mentions ("Fry the onion" -> onion).
    Names are compared in singular form ("tomatoes" = "tomato"); a longer name wins over a
    shorter one inside it ("chilli powder" over "chilli")."""
    names = [(i, normalize(item.name)) for i, item in enumerate(recipe.ingredients) if normalize(item.name)]
    names.sort(key=lambda pair: -len(pair[1]))
    found = []
    for step in recipe.steps:
        text = _phrase(step.text)
        used = []
        for index, name in names:
            if f" {name} " in text:
                used.append(index)
                text = text.replace(f" {name} ", " ")   # "chilli powder" found: don't also count "chilli"
        found.append(sorted(used))
    return found


def cook_plan(recipe: Recipe, people: int | None) -> dict:
    """Amounts for `people` (the recipe's own servings when None or unknown)."""
    servings = recipe.servings
    people = people if (people and servings) else servings
    factor = Fraction(people, servings) if servings and people else Fraction(1)
    ingredients = []
    for item in recipe.ingredients:
        scaled = scale_quantity(item.quantity, factor) if factor != 1 else item.quantity
        ingredients.append({
            "name": item.name, "quantity": scaled if scaled is not None else item.quantity, "unit": item.unit,
            "note": item.note, "optional": item.optional,
            "to_taste": factor != 1 and scaled is None and bool(item.quantity),   # 'a handful': adjust yourself
        })
    steps = [{"text": step.text, "timer_minutes": step.timer_minutes, "ingredients": used}
             for step, used in zip(recipe.steps, step_ingredients(recipe))]
    return {"servings": servings, "people": people, "scaled": factor != 1, "ingredients": ingredients, "steps": steps}


# ---------- saved per person ----------

class CookTimer(BaseModel):
    id: str = Field(max_length=40)
    label: str = Field(max_length=160)
    seconds: int = Field(ge=1, le=24 * 3600)                 # the full length
    ends_at: float | None = None                              # running: when it rings (ms since 1970)
    remaining_ms: float | None = Field(default=None, ge=0)   # paused: what was left
    recipe: dict | None = None                                # {library, id, title}, to go back to it


class CookSession(BaseModel):
    library: Literal["shared", "mine"]
    recipe_id: str = Field(max_length=120)
    title: str = Field(max_length=200)
    people: int | None = Field(default=None, ge=1, le=MAX_PEOPLE)
    stage: Literal["ready", "steps", "done"] = "ready"
    step: int = Field(default=0, ge=0, le=500)
    checked: list[int] = Field(default_factory=list, max_length=200)   # ticked ingredients
    updated_at: float = 0                                               # set by the server (ms)


def _user_file(data_root: Path, uid: str, name: str, empty) -> JsonFile:
    if not UID_PATTERN.fullmatch(uid):   # it becomes a folder name
        raise ValueError("bad user id")
    return JsonFile(data_root / "users" / uid / name, empty)


def now_ms() -> float:
    return time.time() * 1000


class CookingStore:
    """One cooking session and the kitchen timers, per person."""

    def __init__(self, data_root: Path):
        self.data_root = data_root

    def session(self, uid: str) -> CookSession | None:
        raw = _user_file(self.data_root, uid, "cooking.json", dict).read()
        try:
            session = CookSession.model_validate(raw) if raw else None
        except ValueError:
            return None
        if session and now_ms() - session.updated_at > SESSION_DAYS * 24 * 3600 * 1000:
            return None   # too old to offer
        return session

    def save_session(self, uid: str, session: CookSession) -> CookSession:
        session.updated_at = now_ms()
        _user_file(self.data_root, uid, "cooking.json", dict).write(session.model_dump())
        return session

    def end_session(self, uid: str) -> None:
        _user_file(self.data_root, uid, "cooking.json", dict).delete()

    def timers(self, uid: str) -> list[CookTimer]:
        raw = _user_file(self.data_root, uid, "timers.json", list).read()
        timers = []
        for item in raw if isinstance(raw, list) else []:
            try:
                timers.append(CookTimer.model_validate(item))
            except ValueError:
                continue
        return timers

    def save_timers(self, uid: str, timers: list[CookTimer]) -> list[CookTimer]:
        _user_file(self.data_root, uid, "timers.json", list).write([t.model_dump() for t in timers[:MAX_TIMERS]])
        return timers[:MAX_TIMERS]

