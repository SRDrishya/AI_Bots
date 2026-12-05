"""Each person's questions and answers ("Ask"), kept so they can come back to them.

Stored per person in data/users/<uid>/chats.json. A chat is either about one recipe (there is at most
one per recipe, and asking again about that recipe continues it) or general. Old chats and very long
chats are trimmed so the file stays small.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from app.services.auth import UID_PATTERN

MAX_CHATS = 100            # per person; the least recently used go first
MAX_MESSAGES = 60          # per chat; the oldest go first
TITLE_LENGTH = 60


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RecipeRef(BaseModel):
    library: Literal["shared", "mine"]
    id: str
    title: str


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str | None = None                # the question, or the answer
    # assistant only:
    kind: str | None = None                # recipe | scaled | tip | general | suggest | ai | off_topic |
                                           # need_recipe | unanswered
    matched_question: str | None = None    # the stored question that was answered
    recipes: list[RecipeRef] = []          # the recipe the answer is about
    related: list[str] = []                # other questions to try
    qa_ref: dict | None = None             # {"store", "id"}: the stored Q&A that answered (for 👍 / 👎)
    review_id: str | None = None           # an AI answer still waiting for review
    feedback: Literal["up", "down"] | None = None
    at: str


class Chat(BaseModel):
    id: str
    kind: Literal["recipe", "general"]
    recipe: RecipeRef | None = None        # the recipe a "recipe" chat is about
    title: str
    created_at: str
    updated_at: str
    messages: list[ChatMessage] = []

    def summary(self) -> dict:
        return {"id": self.id, "kind": self.kind, "recipe": self.recipe and self.recipe.model_dump(),
                "title": self.title, "updated_at": self.updated_at,
                "questions": sum(m.role == "user" for m in self.messages)}


def new_chat(question: str, recipe: RecipeRef | None) -> Chat:
    stamp = now()
    title = recipe.title if recipe else " ".join(question.split())
    if len(title) > TITLE_LENGTH:
        title = title[:TITLE_LENGTH - 1].rstrip() + "…"
    return Chat(id=uuid.uuid4().hex[:12], kind="recipe" if recipe else "general", recipe=recipe, title=title,
                created_at=stamp, updated_at=stamp)


class ChatStore:
    def __init__(self, data_root: Path):
        self.data_root = data_root
        self._lock = threading.Lock()

    def _path(self, uid: str) -> Path:
        if not UID_PATTERN.fullmatch(uid):   # it becomes a folder name
            raise ValueError("bad user id")
        return self.data_root / "users" / uid / "chats.json"

    def _load(self, uid: str) -> list[Chat]:
        try:
            raw = json.loads(self._path(uid).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return []
        chats = []
        for item in raw.get("chats", []) if isinstance(raw, dict) else []:
            try:
                chats.append(Chat.model_validate(item))
            except ValidationError:
                continue   # skip a damaged entry rather than lose the rest
        return chats

    def _write(self, uid: str, chats: list[Chat]) -> None:
        path = self._path(uid)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps({"chats": [c.model_dump() for c in chats]}, ensure_ascii=False, indent=1),
                        encoding="utf-8")
        temp.replace(path)

    # ---------- public ----------

    def all(self, uid: str) -> list[Chat]:
        """Most recently used first."""
        return sorted(self._load(uid), key=lambda c: c.updated_at, reverse=True)

    def get(self, uid: str, chat_id: str) -> Chat | None:
        return next((c for c in self._load(uid) if c.id == chat_id), None)

    def for_recipe(self, uid: str, library: str, recipe_id: str) -> Chat | None:
        return next((c for c in self._load(uid)
                     if c.recipe and c.recipe.library == library and c.recipe.id == recipe_id), None)

    def save(self, uid: str, chat: Chat) -> Chat:
        with self._lock:
            chat.updated_at = now()
            chat.messages = chat.messages[-MAX_MESSAGES:]
            others = [c for c in self._load(uid) if c.id != chat.id]
            chats = sorted([chat, *others], key=lambda c: c.updated_at, reverse=True)[:MAX_CHATS]
            self._write(uid, chats)
        return chat

    def delete(self, uid: str, chat_id: str) -> bool:
        with self._lock:
            chats = self._load(uid)
            remaining = [c for c in chats if c.id != chat_id]
            if len(remaining) == len(chats):
                return False
            self._write(uid, remaining)
            return True
