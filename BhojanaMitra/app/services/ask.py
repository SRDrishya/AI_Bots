"""Ask about recipes: answers come from ready-made Q&A (faq.py), found with the local search model
(the retrieval part of RAG). No AI runs while someone waits, so asking is free, instant and unlimited.

  - "for 6 people" is worked out in code from the recipe (scale_recipe).
  - "what can I make with rava?" runs the recipe search and suggests recipes.
  - Otherwise the question is compared with the stored questions: the open recipe's (when asking
    about one recipe) or every recipe you can see, plus the general kitchen knowledge. Recipes named
    in the question, or the one the last answer was about, count a little extra, and a follow-up
    like "how long does it take?" is matched against that recipe's questions in their "it" form.
  - If nothing is close enough, the reply says so, offers the closest questions to try, and the
    question is noted (data/unanswered.jsonl) so an answer can be added.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from app.models import Recipe
from app.services.faq import QA, parse_people, scale_recipe
from app.services.search import normalize

# Similarity of a question to a stored question (bge-small, both embedded the same way). Measured on
# the starter recipes and knowledge: rewordings of a stored question score 0.80-0.99; unrelated
# questions ("best laptop to buy", "how do I play guitar") at most 0.62.
ANSWER_MIN = 0.78          # at least this close to answer
RELATED_MIN = 0.74         # other close questions, offered next to an answer
TRY_MIN = 0.66             # closest questions offered when there's no answer
CONTEXT_BOOST = 0.03       # a Q&A of a recipe named in the question, or the one being talked about
MAX_RELATED = 3
MAX_SUGGESTED = 5

ReplyKind = Literal["recipe", "tip", "general", "scaled", "suggest", "need_recipe", "unanswered"]


@dataclass
class Candidate:
    qa: QA
    recipe_key: tuple[str, str] | None = None   # (library, recipe id) for recipe Q&A


@dataclass
class Reply:
    kind: ReplyKind
    text: str | None = None
    matched_question: str | None = None
    recipe_keys: list[tuple[str, str]] = field(default_factory=list)   # the recipe(s) the answer is about
    related: list[str] = field(default_factory=list)


def _title_names(title: str) -> list[str]:
    names = [normalize(re.sub(r"\(.*?\)", " ", title)), *(normalize(n) for n in re.findall(r"\((.*?)\)", title))]
    return [n for n in names if n]


def mentioned(question: str, recipes: list[Recipe]) -> list[Recipe]:
    """Recipes whose dish name appears in the question ("how long does tomato rice take?")."""
    text = f" {normalize(question)} "
    return [r for r in recipes if any(f" {name} " in text for name in _title_names(r.title))]


def without_dish_name(question: str, title: str) -> str:
    """'What to serve with tomato rice?' -> 'What to serve with it?' (also 'chitranna' for
    'Lemon Rice (Chitranna)'). Unchanged when the question doesn't name the dish."""
    names = [title, re.sub(r"\s*\(.*?\)", "", title), *re.findall(r"\((.*?)\)", title)]
    for name in sorted({n.strip() for n in names if n.strip()}, key=len, reverse=True):
        question = re.sub(rf"\b{re.escape(name)}\b", "it", question, flags=re.IGNORECASE)
    return question


_SUGGEST = re.compile(
    r"^(?:what|which)\s+(?:dish(?:es)?\s+|recipes?\s+)?(?:can|should|could|shall)\s+i\s+(?:make|cook|prepare)\b(?P<a>.*)$"
    r"|^(?:suggest|recommend)\b(?P<b>.*)$"
    r"|^(?:any\s+)?(?:ideas?|recipes?|dishes)\s+(?P<c>(?:for|with|using)\b.*)$",
    re.IGNORECASE)


def suggestion_terms(question: str) -> list[str] | None:
    """'What can I make with rava and curd?' -> ['rava', 'curd']; 'suggest something for breakfast'
    -> ['breakfast']. None when the question isn't asking for recipe ideas."""
    match = _SUGGEST.match(question.strip().rstrip("?!. "))
    if not match:
        return None
    rest = next(g for g in match.groups() if g is not None).strip()
    rest = re.sub(r"^(?:me\s+)?(?:a\s+|some\s+)?(?:recipes?|dish(?:es)?|something|anything)\b", "", rest,
                  flags=re.IGNORECASE).strip()
    using = re.match(r"^(?:with|using|from)\s+(.*)$", rest, flags=re.IGNORECASE)
    if using:
        items = re.split(r"\s*(?:,|\band\b|&)\s*", using.group(1))
        return [i for i in (re.sub(r"^(?:some|a|an)\s+", "", x).strip() for x in items) if i] or None
    rest = re.sub(r"^(?:for|in)\s+(?:the\s+)?", "", rest, flags=re.IGNORECASE).strip()
    return [rest] if rest else None


def scaled_reply(question: str, recipe: Recipe | None, recipe_key: tuple[str, str] | None) -> Reply | None:
    """'For 6 people' questions. None if the question isn't one."""
    people = parse_people(question)
    if people is None:
        return None
    if recipe is None or recipe_key is None:
        return Reply("need_recipe")
    return Reply("scaled", scale_recipe(recipe, people), recipe_keys=[recipe_key])


def best_answer(candidates: list[Candidate], scores: dict[int, float], context: set[tuple[str, str]]) -> Reply:
    """candidates[i] has similarity scores[i]. Picks the best stored answer, or says there is none."""
    ranked = []
    for i, candidate in enumerate(candidates):
        if i not in scores:
            continue
        boost = CONTEXT_BOOST if candidate.recipe_key in context else 0.0
        ranked.append((scores[i] + boost, candidate))
    ranked.sort(key=lambda item: -item[0])

    def others(skip: QA | None, minimum: float) -> list[str]:
        seen = {skip.question, skip.answer} if skip else set()
        questions = []
        for score, candidate in ranked:
            if score < minimum or len(questions) == MAX_RELATED:
                break
            qa = candidate.qa
            if qa.question not in seen and qa.answer not in seen:   # one wording per answer
                seen.update((qa.question, qa.answer))
                questions.append(qa.question)
        return questions

    if ranked and ranked[0][0] >= ANSWER_MIN:
        top = ranked[0][1]
        return Reply(top.qa.kind, top.qa.answer, matched_question=top.qa.question,
                     recipe_keys=[top.recipe_key] if top.recipe_key else [], related=others(top.qa, RELATED_MIN))
    return Reply("unanswered", related=others(None, TRY_MIN))


class UnansweredLog:
    """Questions nobody had an answer for, so answers can be added (no user ids are kept)."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def add(self, question: str, recipe_title: str | None) -> None:
        line = json.dumps({"question": question, "recipe": recipe_title,
                           "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, ensure_ascii=False)
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as file:
                file.write(line + "\n")
