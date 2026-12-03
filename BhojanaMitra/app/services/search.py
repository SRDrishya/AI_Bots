"""Recipe search: one box for a dish name, a list of ingredients, or an idea.

Each search term (one chip in the UI) is read in this order:

1. Dish name: "tomato rice", "tmoto rice" (typos are fine), "sambar", "chutney".
   If any term names a dish, only those dishes are shown. A single plain ingredient such as
   "tomato" is not a dish name, even though "Tomato Rice" contains it. Separate chips that
   together spell a dish name ("Tomato" + "Rice") count as that dish too.
2. Ingredients: "tomato", "onion", "rice". Recipes that use them, ranked by how much of each
   recipe you already have, with what's missing. Matching works on the structured ingredient names:
     - words are compared in singular form ("tomatoes" = "tomato", "chillies" = "chilli"),
     - a term matches an ingredient when all the term's words are in it ("dal" matches "toor dal"),
       or all the ingredient's words are in the term ("basmati rice" matches "rice"), unless the
       difference is a product word ("chilli" doesn't match "chilli powder", "rice" not "rice flour").
   Kitchen basics (salt, oil, water...) and optional ingredients never count as missing.
3. Similar recipes: anything else ("something for breakfast", "spicy paneer curry") goes to the
   semantic index (recipe_index.py, the retrieval part of RAG). Only close matches are shown, so an
   unrelated query ("chocolate cake") finds nothing instead of random recipes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Callable

from app.models import Recipe

# Assumed to be in every kitchen, so they never count as "missing".
PANTRY_BASICS = {
    "salt", "water", "oil", "sugar", "turmeric", "turmeric powder", "chilli powder", "red chilli powder",
    "mustard seed", "cumin", "cumin seed", "hing", "asafoetida", "pepper", "pepper powder", "black pepper",
}
# Different words people use for the same thing (all compared after singularising).
SYNONYMS = {"curd": "yogurt", "dahi": "yogurt", "chili": "chilli", "chilly": "chilli", "coriander leaf": "coriander",
            "cilantro": "coriander", "capsicum": "bell pepper", "brinjal": "eggplant", "aubergine": "eggplant",
            "mutta": "egg", "shallot": "small onion"}
IRREGULAR = {"leaves": "leaf", "tomatoes": "tomato", "potatoes": "potato", "chillies": "chilli",
             "chilies": "chilli", "cloves": "clove", "knives": "knife"}


def _singular(word: str) -> str:
    if word in IRREGULAR:
        return IRREGULAR[word]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def normalize(name: str) -> str:
    words = [_singular(w) for w in re.findall(r"[a-z]+", name.lower())]
    text = " ".join(words)
    return SYNONYMS.get(text, text)


def _words(name: str) -> set[str]:
    return set(normalize(name).split())


# Words that make a different product: "chilli" is not "chilli powder", "rice" is not "rice flour".
FORM_WORDS = {"powder", "paste", "flour", "oil", "sauce", "masala", "pickle", "essence", "extract", "milk"}


def _matches(term: str, ingredient: str) -> bool:
    term_words, ingredient_words = _words(term), _words(ingredient)
    if not term_words or not ingredient_words:
        return False
    if term_words <= ingredient_words:
        extra = ingredient_words - term_words
    elif ingredient_words <= term_words:
        extra = term_words - ingredient_words
    else:
        return False
    return not (extra & FORM_WORDS)


def _is_basic(ingredient: str) -> bool:
    return normalize(ingredient) in {normalize(b) for b in PANTRY_BASICS}


@dataclass
class SearchResult:
    recipe: Recipe
    matched_terms: list[str] = field(default_factory=list)   # your terms this recipe matched
    have: list[str] = field(default_factory=list)            # recipe ingredients you have (or basics)
    missing: list[str] = field(default_factory=list)         # recipe ingredients you still need
    checked: bool = False      # True when your ingredients were checked against this recipe
    needed: int = 0            # main ingredients: not optional, not kitchen basics
    needed_have: int = 0       # how many of those you have
    score: float = 0.0         # dish-name or similarity score, for ordering

    @property
    def can_make(self) -> bool:
        return self.checked and not self.missing

    @property
    def coverage(self) -> float:
        """Share of the recipe's main ingredients you have (1.0 = everything)."""
        return self.needed_have / self.needed if self.needed else 1.0


@dataclass
class SearchOutcome:
    mode: str                  # dish | ingredients | similar | none
    results: list[SearchResult]


# ---------- dish names ----------

DISH_FUZZY_MIN = 0.85        # how close a misspelt name must be ("tmoto rice" vs "tomato rice" = 0.95)


def _title_names(title: str) -> list[str]:
    """'Lemon Rice (Chitranna)' -> ['lemon rice chitranna', 'lemon rice', 'chitranna']"""
    names = [normalize(title), normalize(re.sub(r"\(.*?\)", " ", title))]
    names += [normalize(inner) for inner in re.findall(r"\((.*?)\)", title)]
    return [n for n in dict.fromkeys(names) if n]


def _dish_score(term: str, title: str) -> float:
    """1.0 when every word of the term is in the dish name, else how alike they are (0..1).
    A misspelt term is compared with each run of the same number of words in the name, so
    "sambr" is compared with "sambar" in "Drumstick Sambar"."""
    term_norm = normalize(term)
    if not term_norm:
        return 0.0
    if set(term_norm.split()) <= set(normalize(title).split()):
        return 1.0
    size = len(term_norm.split())
    candidates = set(_title_names(title))
    for name in _title_names(title):
        words = name.split()
        candidates.update(" ".join(words[i:i + size]) for i in range(len(words) - size + 1))
    return max(SequenceMatcher(None, term_norm, c).ratio() for c in candidates)


def _is_ingredient_name(term: str, recipes: list[Recipe]) -> bool:
    """True if the term is itself an ingredient of some recipe ("tomato", "dal"), not just part of one."""
    term_words = _words(term)
    return any(term_words <= _words(i.name) and not ((_words(i.name) - term_words) & FORM_WORDS)
               for r in recipes for i in r.ingredients)


def _combined_dish(terms: list[str], recipes: list[Recipe]) -> list[tuple[Recipe, float]]:
    """Several chips that together spell a dish name ("Tomato" + "Rice" = "Tomato Rice", typos ok).
    Compared with whole names only, so a pantry list like tomato + onion + rice is not a dish."""
    if len(terms) < 2:
        return []
    combined = normalize(" ".join(terms))
    hits = []
    for recipe in recipes:
        score = max(1.0 if combined == name else SequenceMatcher(None, combined, name).ratio()
                    for name in _title_names(recipe.title))
        if score >= DISH_FUZZY_MIN:
            hits.append((recipe, score))
    return hits


def _dish_terms(terms: list[str], recipes: list[Recipe]) -> dict[str, list[tuple[Recipe, float]]]:
    """Terms that name a dish -> the recipes they name, with a score."""
    found = {}
    for term in terms:
        exact_words_ok = len(_words(term)) > 1 or not _is_ingredient_name(term, recipes)
        hits = []
        for recipe in recipes:
            score = _dish_score(term, recipe.title)
            if score >= 1.0 and exact_words_ok or DISH_FUZZY_MIN <= score < 1.0:
                hits.append((recipe, score))
        if hits:
            found[term] = hits
    return found


# ---------- ingredients ----------

def _check_ingredients(recipe: Recipe, terms: list[str]) -> SearchResult:
    result = SearchResult(recipe, checked=bool(terms))
    if not terms:
        return result
    matched: set[str] = set()
    for item in recipe.ingredients:
        hits = [t for t in terms if _matches(t, item.name)]
        matched.update(hits)
        basic = _is_basic(item.name)
        if not basic and not item.optional:
            result.needed += 1
            result.needed_have += bool(hits)
        if hits or basic:
            result.have.append(item.name)
        elif not item.optional:
            result.missing.append(item.name)
    result.matched_terms = [t for t in terms if t in matched]   # in the order you typed
    return result


# ---------- similar recipes (semantic) ----------

SIMILAR_MIN = 0.62           # below this a recipe is unrelated (measured: "chocolate cake" tops out at 0.55)
SIMILAR_BAND = 0.06          # show recipes this close to the best one
SIMILAR_MAX = 5
TAG_BOOST = 0.05             # a query word that is one of the recipe's tags, its cuisine or its diet


def _similar(recipes: list[Recipe], query: str, similarities: dict[str, float]) -> list[SearchResult]:
    query_words = _words(query)
    scored = []
    for recipe in recipes:
        if recipe.id not in similarities:
            continue
        labels = {w for tag in recipe.tags for w in _words(tag)} | _words(recipe.cuisine or "") | _words(recipe.diet or "")
        score = similarities[recipe.id] + (TAG_BOOST if query_words & labels else 0.0)
        scored.append(SearchResult(recipe, score=score))
    if not scored:
        return []
    best = max(r.score for r in scored)
    cutoff = max(SIMILAR_MIN, best - SIMILAR_BAND)
    close = sorted((r for r in scored if r.score >= cutoff), key=lambda r: -r.score)
    return close[:SIMILAR_MAX]


# ---------- search ----------

Similarity = Callable[[str], dict[str, float]]   # query -> {recipe id: similarity}


def search(recipes: list[Recipe], terms: list[str], similarity: Similarity | None = None,
           limit: int = 20) -> SearchOutcome:
    terms = list(dict.fromkeys(t.strip() for t in terms if t.strip()))
    if not terms or not recipes:
        return SearchOutcome("none", [])

    # 1. Dish names: show just those dishes; any other terms are checked as your ingredients.
    combined = _combined_dish(terms, recipes)
    if combined:
        results = [SearchResult(recipe, matched_terms=[" ".join(terms)], score=score) for recipe, score in combined]
        results.sort(key=lambda r: (-r.score, r.recipe.title.lower()))
        return SearchOutcome("dish", results[:limit])
    dishes = _dish_terms(terms, recipes)
    if dishes:
        ingredient_terms = [t for t in terms if t not in dishes]
        best: dict[str, SearchResult] = {}
        for term, hits in dishes.items():
            for recipe, score in hits:
                if recipe.id not in best or score > best[recipe.id].score:
                    result = _check_ingredients(recipe, ingredient_terms)
                    result.matched_terms = [term, *result.matched_terms]
                    result.score = score
                    best[recipe.id] = result
        results = sorted(best.values(), key=lambda r: (-r.score, r.recipe.title.lower()))
        return SearchOutcome("dish", results[:limit])

    # 2. Ingredients.
    results = [r for r in (_check_ingredients(recipe, terms) for recipe in recipes) if r.matched_terms]
    if results:
        # Recipes you can make first; then the ones using more of what you listed (tomato + onion +
        # rice: Tomato Rice uses all three); then by how much of the recipe you already have;
        # then fewest missing.
        results.sort(key=lambda r: (not r.can_make, -len(r.matched_terms), -r.coverage, len(r.missing),
                                    r.recipe.title.lower()))
        return SearchOutcome("ingredients", results[:limit])

    # 3. Similar recipes from the semantic index.
    if similarity:
        query = ", ".join(terms)
        similar = _similar(recipes, query, similarity(query))
        if similar:
            return SearchOutcome("similar", similar)
    return SearchOutcome("none", [])
