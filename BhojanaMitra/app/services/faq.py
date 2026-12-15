"""Ready-made questions and answers ("Q&A documents") that Ask searches, so no AI runs while
someone waits for an answer.

Three kinds:
  recipe   facts worked out by code from each recipe: time, servings, ingredients and amounts,
           steps, cooking times, veg / non-veg, tips from the recipe's notes. Always up to date.
  tip      practical tips for each recipe (substitutes, storage, fixes, what to serve with), written
           by AI once per recipe in the background and kept in data/<library>/faq/<recipe id>.json.
           Written again only when the recipe changes.
  general  general kitchen knowledge from the Markdown files in knowledge/ (anyone running the app
           can add or edit them; changes are picked up automatically).

"For 6 people" is not stored: scale_recipe() works the amounts out from the recipe's servings.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path
from typing import Awaitable, Callable, Literal

from pydantic import BaseModel, Field

from app.models import Recipe, recipe_time
from app.services import ai
from app.services.errors import AIError
from app.services.recipe_index import EmbedFn, VectorIndex

log = logging.getLogger(__name__)

QAKind = Literal["recipe", "tip", "general"]
MAX_INGREDIENT_QAS = 25
GENERIC = "~it"   # index key suffix of a question's "it" form


@dataclass(frozen=True)
class QA:
    id: str                  # unique within its library (or within knowledge/)
    question: str
    answer: str
    kind: QAKind
    recipe_id: str | None = None
    title: str | None = None   # the recipe's title, for recipe Q&A
    shown: str | None = None   # for a learned wording: the original question, which is what people see

    @property
    def display(self) -> str:
        return self.shown or self.question

    @property
    def generic(self) -> str | None:
        """The question with the dish name as "it" ("How long does it take to make?"), to match
        questions asked while that recipe is open. None for general knowledge."""
        if self.title is None:
            return None
        generic = re.sub(re.escape(self.title), "it", self.question, flags=re.IGNORECASE)
        return generic if generic != self.question else None

    @property
    def document(self) -> str:
        """What gets embedded: just the question. Questions are matched with questions, which
        measured much sharper than including the answer."""
        return self.question


# ---------- recipe facts (code) ----------

def _amount(item) -> str:
    return " ".join(x for x in (item.quantity, item.unit) if x)


def _ingredient_line(item, quantity: str | None = None) -> str:
    amount = " ".join(x for x in (quantity if quantity is not None else item.quantity, item.unit) if x)
    line = f"{amount} {item.name}" if amount else item.name
    if item.note:
        line += f", {item.note}"
    if item.optional:
        line += " (optional)"
    return line


def _minutes(value: float) -> str:
    value = round(value)
    if value < 60:
        return f"{value} minute{'s' if value != 1 else ''}"
    hours, minutes = divmod(value, 60)
    return f"{hours} hour{'s' if hours != 1 else ''}" + (f" {minutes} min" if minutes else "")


DIET_ANSWERS = {
    "veg": "Yes, {t} is vegetarian: no meat, fish or egg.",
    "vegan": "Yes, {t} is vegan: no meat, fish, egg, milk, curd, ghee or other animal products.",
    "egg": "{t} has egg, but no meat or fish. It isn't vegetarian if you don't eat egg.",
    "non-veg": "No, {t} is non-vegetarian: it has meat or fish.",
}


def fact_qas(recipe: Recipe) -> list[QA]:
    t = recipe.title
    rid = recipe.id
    qas: list[QA] = []

    def add(key: str, question: str, answer: str) -> None:
        qas.append(QA(f"{rid}#{key}", question, answer, "recipe", rid, t))

    minutes, source = recipe_time(recipe)
    if source == "stated":
        add("time", f"How long does {t} take to make?", f"{t} takes about {_minutes(minutes)} in total.")
    elif source == "steps":
        add("time", f"How long does {t} take to make?",
            f"The recipe doesn't give a total time. The timed steps add up to {_minutes(minutes)}; "
            "add some time for chopping and the other steps.")
    else:
        add("time", f"How long does {t} take to make?", f"The recipe doesn't say how long {t} takes.")

    add("servings", f"How many people does {t} serve?",
        f"{t} serves {recipe.servings}." if recipe.servings
        else f"The recipe doesn't say how many people {t} serves.")

    if recipe.ingredients:
        add("ingredients", f"What ingredients do I need for {t}?",
            "You need:\n" + "\n".join(f"- {_ingredient_line(i)}" for i in recipe.ingredients))
    for number, item in enumerate(recipe.ingredients[:MAX_INGREDIENT_QAS]):
        amount = _amount(item)
        detail = f", {item.note}" if item.note else ""
        answer = (f"{t} uses {amount} {item.name}{detail}." if amount
                  else f"{t} uses {item.name}{detail}, but the recipe doesn't say how much.")
        if item.optional:
            answer += " It's optional."
        add(f"ingredient-{number}", f"How much {item.name} goes into {t}?", answer)

    optional = [i.name for i in recipe.ingredients if i.optional]
    if optional:
        add("optional", f"Which ingredients can I leave out of {t}?",
            f"The recipe marks these as optional: {', '.join(optional)}.")

    if recipe.steps:
        method = "\n".join(f"{n}. {s.text}" for n, s in enumerate(recipe.steps, 1))
        add("steps", f"How do I make {t}?", method)
        add("steps-list", f"What are the steps to make {t}?", method)
    timed = [s for s in recipe.steps if s.timer_minutes]
    if timed:
        add("timers", f"What are the cooking times for {t}?",
            "\n".join(f"- {s.text} ({_minutes(s.timer_minutes)})" for s in timed))

    if recipe.diet in DIET_ANSWERS:
        answer = DIET_ANSWERS[recipe.diet].format(t=t)
        add("diet", f"Is {t} vegetarian or vegan?", answer)
        add("diet-veg", f"Is {t} veg or non-veg?", answer)
    if recipe.notes:
        add("notes", f"Any tips for making {t}?", recipe.notes)
    return qas


# ---------- scaling for N people (code) ----------

NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20}
_NUM = r"(\d{1,3}|" + "|".join(NUMBER_WORDS) + r")"
_PEOPLE = [
    re.compile(_NUM + r"\s*(?:people|persons?|members|servings?|guests|adults|pax|plates)\b"),
    re.compile(r"\b(?:serves?|feeds?|serving)\s+" + _NUM + r"\b"),
    re.compile(r"\bfor\s+" + _NUM + r"\s*(?:of us)?\s*[?.!]*$"),   # "can I make it for 6?"
]
MAX_PEOPLE = 200


def parse_people(question: str) -> int | None:
    """'make it for 6 people' -> 6, 'to serve ten' -> 10; None when the question isn't about that."""
    text = question.lower().strip()
    for pattern in _PEOPLE:
        match = pattern.search(text)
        if match:
            word = match.group(1)
            people = int(word) if word.isdigit() else NUMBER_WORDS[word]
            return people if 0 < people <= MAX_PEOPLE else None
    return None


UNICODE_FRACTIONS = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8"}
SHOW_FRACTIONS = {Fraction(1, 4): "¼", Fraction(1, 3): "⅓", Fraction(1, 2): "½", Fraction(2, 3): "⅔",
                  Fraction(3, 4): "¾"}
_NUMBER = re.compile(r"^\s*(\d+(?:\.\d+)?)(?:\s+(\d+)/(\d+))?\s*$|^\s*(\d+)/(\d+)\s*$")


def _parse_amount(text: str) -> Fraction | None:
    for symbol, plain in UNICODE_FRACTIONS.items():
        text = re.sub(rf"(\d){symbol}", rf"\1 {plain}", text).replace(symbol, plain)
    match = _NUMBER.match(text)
    if not match:
        return None
    if match.group(1):
        value = Fraction(match.group(1)).limit_denominator(100)
        if match.group(2):
            value += Fraction(int(match.group(2)), int(match.group(3)))
        return value
    return Fraction(int(match.group(4)), int(match.group(5)))


def _show_amount(value: Fraction) -> str:
    """Rounded to what you'd measure in a kitchen: quarters and thirds below 10, whole numbers above."""
    if value >= 10:
        return str(round(value))
    whole = int(value)
    rest = value - whole
    nearest = min([Fraction(0), Fraction(1), *SHOW_FRACTIONS], key=lambda f: abs(f - rest))
    if nearest == 1:
        whole, nearest = whole + 1, Fraction(0)
    text = (str(whole) if whole else "") + SHOW_FRACTIONS.get(nearest, "")
    return text or "a little"


def scale_quantity(quantity: str | None, factor: Fraction) -> str | None:
    """'1/2' x 2 -> '1', '2-3' x 2 -> '4-6'. None when the amount isn't a number ('a handful')."""
    if not quantity:
        return None
    parts = re.split(r"\s*(?:-|–|to)\s*", quantity.strip())
    values = [_parse_amount(p) for p in parts]
    if len(parts) > 2 or any(v is None for v in values):
        return None
    return "-".join(_show_amount(v * factor) for v in values)


def scale_recipe(recipe: Recipe, people: int) -> str:
    t = recipe.title
    if not recipe.servings:
        return (f"The recipe doesn't say how many people {t} serves, so I can't work out the amounts "
                f"for {people}. Here is what it uses:\n"
                + "\n".join(f"- {_ingredient_line(i)}" for i in recipe.ingredients))
    if people == recipe.servings:
        return f"{t} already serves {people}, so use the amounts as they are."
    factor = Fraction(people, recipe.servings)
    lines = []
    for item in recipe.ingredients:
        scaled = scale_quantity(item.quantity, factor)
        if scaled is not None:
            lines.append(f"- {_ingredient_line(item, scaled)}")
        elif item.quantity:
            lines.append(f"- {_ingredient_line(item)} (adjust to taste)")
        else:
            lines.append(f"- {_ingredient_line(item)}")
    note = ("Salt and spices: add a little less than this at first, taste, then add more. "
            "Cooking times stay about the same, but use a bigger pan or cooker.")
    if factor < 1:
        note = "Salt and spices: taste and adjust. Small amounts cook a little faster, so keep an eye on it."
    return f"{t} for {people} (the recipe is for {recipe.servings}):\n" + "\n".join(lines) + "\n\n" + note


# ---------- general kitchen knowledge (knowledge/*.md) ----------

def parse_knowledge(text: str, source: str) -> list[QA]:
    """A knowledge file is Markdown: each '## ' heading is a question (other wordings of the same
    question go after ' | '), and the text below it is the answer."""
    qas = []
    sections = re.split(r"^##\s+", text, flags=re.MULTILINE)[1:]
    for number, section in enumerate(sections):
        heading, _, body = section.partition("\n")
        questions = [q.strip() for q in heading.split("|") if q.strip()]
        answer = body.strip()
        if not questions or not answer:
            continue
        for variant, question in enumerate(questions):
            qas.append(QA(f"{source}#{number}.{variant}", question, answer, "general"))
    return qas


class Knowledge:
    """General kitchen Q&A: the files in knowledge/ (re-read whenever a file changes) plus approved
    general questions (`learned`), with the wordings people taught it (`wordings`)."""

    def __init__(self, folder: Path, index: VectorIndex, learned=None, wordings=None):
        self.folder = folder
        self.index = index
        self.learned = learned
        self.wordings = wordings
        self._lock = threading.Lock()
        self._stamp: tuple = ()
        self._files: list[QA] = []

    def file_qas(self) -> list[QA]:
        files = sorted(self.folder.glob("*.md")) if self.folder.is_dir() else []
        stamp = tuple((f.name, f.stat().st_mtime_ns) for f in files)
        with self._lock:
            if stamp != self._stamp:
                qas = []
                for file in files:
                    qas += parse_knowledge(file.read_text(encoding="utf-8"), f"kb:{file.stem}")
                self._files, self._stamp = qas, stamp
            return self._files

    def qas(self) -> list[QA]:
        qas = [*self.file_qas(), *(self.learned.general_qas() if self.learned else [])]
        return self.wordings.expand(qas) if self.wordings else qas


# ---------- tips (AI, once per recipe) ----------

class TipDraft(BaseModel):
    question: str = Field(description="A question a home cook would ask about this dish, in simple words")
    other_wordings: list[str] = Field(default_factory=list,
                                      description="Two other short ways people ask the same question")
    answer: str = Field(description="Short, practical answer (at most 60 words)")


class RecipeTips(BaseModel):
    tips: list[TipDraft]
    goes_with: list[str] = Field(default_factory=list,
                                 description="2-4 dishes commonly served with this one, by their common names")


TIP_PROMPT = """You are helping a home cooking app. Below is one recipe. Write 6 to 8 questions that \
home cooks often ask about this dish, with short, practical answers, so the app can answer them later \
without asking you again.

Cover what is useful for this dish, for example: a substitute for a key ingredient that people may not \
have; making it without onion and garlic, or less spicy for children (only if it makes sense); how long \
it keeps and how to store or reheat it; a common mistake and how to fix it; what to serve it with; \
whether it can be made ahead.

Rules:
- Don't repeat what the recipe already answers directly (its time, servings, ingredient amounts, steps).
- Never contradict the recipe. Be accurate and safe; don't invent health claims.
- Storage must be food-safe: cooked rice dishes go in the fridge within an hour of cooking, are eaten within a day and reheated only once until steaming hot; other cooked dishes keep 2 to 3 days in the fridge. Never suggest leaving cooked food out overnight.
- Write questions the way people really ask them: short and simple ("What should I serve with Tomato Rice?", "Can I make Tomato Rice without onion?"). Each question mentions the dish by name.
- other_wordings: two more short ways people ask the same thing, also naming the dish ("What goes with Tomato Rice?", "Side dish for Tomato Rice").
- Answers in English, at most 60 words, plain text, no markdown.
- goes_with: 2 to 4 dishes people commonly serve with this one, using the ones the recipe's notes name first. Short common dish names in Title Case ("Cucumber Raita", "Potato Fry", "Coconut Chutney"). Only real dishes: not plain items like "rice", "curd" or "salad", and not this dish itself.
"""


TIP_VERSION = 4   # bump when TIP_PROMPT changes: every recipe's tips are then written again


def recipe_hash(recipe: Recipe) -> str:
    """Changes when the recipe (or the tip prompt) changes, so its tips are written again."""
    content = f"{TIP_VERSION}:" + recipe.model_dump_json(include={"title", "ingredients", "steps", "notes", "servings", "diet"})
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


TipWriter = Callable[[Recipe], Awaitable[RecipeTips]]   # injectable so tests make no AI calls


def recipe_text(recipe: Recipe) -> str:
    """The whole recipe as plain text, for the AI."""
    lines = [f"Title: {recipe.title}"]
    for label, value in (("Description", recipe.description), ("Cuisine", recipe.cuisine), ("Diet", recipe.diet),
                         ("Serves", recipe.servings),
                         ("Total time", recipe.total_minutes and f"{recipe.total_minutes} min")):
        if value:
            lines.append(f"{label}: {value}")
    lines.append("Ingredients:")
    lines += [f"- {_ingredient_line(item)}" for item in recipe.ingredients]
    lines.append("Steps:")
    lines += [f"{n}. {step.text}" for n, step in enumerate(recipe.steps, 1)]
    if recipe.notes:
        lines.append(f"Notes: {recipe.notes}")
    return "\n".join(lines)


async def ai_tip_writer(recipe: Recipe) -> RecipeTips:
    prompt = f"<recipe>\n{recipe_text(recipe)}\n</recipe>\n\n{TIP_PROMPT}"
    result, _model = await ai.ask_json(prompt=prompt, schema=RecipeTips, only="gemini", patient=True)
    tips = [t for t in result.tips if t.question.strip() and t.answer.strip()][:10]
    goes_with = [" ".join(name.split()) for name in result.goes_with if name.strip()]
    return RecipeTips(tips=tips, goes_with=list(dict.fromkeys(goes_with))[:4])


RETRY_AFTER = timedelta(minutes=30)   # after a failure (Gemini overloaded, or the free allowance ran out)


class TipStore:
    """Tips for one library's recipes, one file per recipe in data/<library>/faq/."""

    def __init__(self, folder: Path):
        self.folder = folder

    def _path(self, recipe_id: str) -> Path:
        return self.folder / f"{recipe_id}.json"

    def _read(self, recipe_id: str) -> dict | None:
        try:
            return json.loads(self._path(recipe_id).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return None

    def qas(self, recipe: Recipe) -> list[QA]:
        data = self._read(recipe.id) or {}
        qas = []
        for n, tip in enumerate(data.get("tips", [])):
            wordings = [tip["question"], *tip.get("other_wordings", [])]
            for variant, question in enumerate(dict.fromkeys(w.strip() for w in wordings if w.strip())):
                qas.append(QA(f"{recipe.id}#tip-{n}.{variant}", question, tip["answer"], "tip", recipe.id,
                              recipe.title))
        return qas

    def needs_tips(self, recipe: Recipe, now: datetime | None = None) -> bool:
        """True when there are no tips for this version of the recipe, unless writing them failed
        recently (then it waits RETRY_AFTER before trying again)."""
        data = self._read(recipe.id) or {}
        current = recipe_hash(recipe)
        if data.get("recipe_hash") == current:
            return False
        if data.get("failed_hash") == current and data.get("failed_at"):
            waited = (now or datetime.now(timezone.utc)) - datetime.fromisoformat(data["failed_at"])
            return waited > RETRY_AFTER
        return True

    def _write(self, recipe_id: str, data: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        temp = self._path(recipe_id).with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        temp.replace(self._path(recipe_id))

    def goes_with(self, recipe_id: str) -> list[str]:
        """Dishes the AI said go well with this recipe (written with its tips)."""
        return list((self._read(recipe_id) or {}).get("goes_with", []))

    def save(self, recipe: Recipe, written: RecipeTips) -> None:
        self._write(recipe.id, {"recipe_hash": recipe_hash(recipe), "tips": [t.model_dump() for t in written.tips],
                                "goes_with": written.goes_with,
                                "written_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})

    def mark_failed(self, recipe: Recipe) -> None:
        # Keep the old tips (if any) until new ones are written; remember when it failed.
        old = self._read(recipe.id) or {}
        self._write(recipe.id, {**old, "failed_hash": recipe_hash(recipe),
                                "failed_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})

    def prune(self, recipe_ids: set[str]) -> None:
        """Remove tips of recipes that no longer exist."""
        if self.folder.is_dir():
            for file in self.folder.glob("*.json"):
                if file.stem not in recipe_ids:
                    file.unlink(missing_ok=True)


# ---------- one library's Q&A ----------

class FaqBank:
    """All Q&A for one library: facts (code), tips (AI, stored), approved questions (`learned`) and
    the wordings people taught it (`wordings`), with their search index."""

    def __init__(self, data_dir: Path, embed: EmbedFn, learned, wordings):
        self.tips = TipStore(data_dir / "faq")
        self.index = VectorIndex(data_dir / "qa_index.json", embed)
        self.learned = learned
        self.wordings = wordings

    def qas(self, recipes: list[Recipe]) -> list[QA]:
        qas = [qa for recipe in recipes for qa in (*fact_qas(recipe), *self.tips.qas(recipe))]
        qas += self.learned.recipe_qas({r.id: r for r in recipes})
        return self.wordings.expand(qas)

    def scores(self, query: str, qas: list[QA]) -> dict[str, float]:
        """Similarity of the query to each Q&A's question (key: its id) and to its "it" form
        (key: id + GENERIC). Pass the library's whole set: the stored index keeps exactly what it is given."""
        documents = {qa.id: qa.document for qa in qas}
        documents.update({qa.id + GENERIC: qa.generic for qa in qas if qa.generic})
        return self.index.scores(query, documents, symmetric=True)


TIP_PAUSE = 5.0   # seconds between recipes, to stay well inside the free allowance


async def fill_tips(banks: list[tuple[list[Recipe], TipStore]], writer: TipWriter, pause: float = TIP_PAUSE) -> int:
    """Write tips for recipes that have none for their current version, one at a time. Stops at the
    first failure (usually the allowance ran out); those recipes are tried again later.
    -> how many recipes got tips."""
    written = 0
    for recipes, store in banks:
        store.prune({r.id for r in recipes})
        for recipe in recipes:
            if not store.needs_tips(recipe):
                continue
            if written:
                await asyncio.sleep(pause)
            try:
                result = await writer(recipe)
            except AIError as exc:
                log.warning("Couldn't write tips for %s (%s); will try again later", recipe.id, exc)
                store.mark_failed(recipe)
                return written
            store.save(recipe, result)
            written += 1
            log.info("Wrote %d tips for %s", len(result.tips), recipe.id)
    return written
