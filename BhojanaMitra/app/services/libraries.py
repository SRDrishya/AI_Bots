"""All recipe libraries: one shared by everyone, and one private library per person.

  recipes/shared/            shared library files (the starter recipes + uploads marked "share")
  recipes/users/<uid>/       one person's private files
  data/shared/, data/users/<uid>/   their converted recipes, file list and search index

A person sees the shared library plus their own. A private library is created the first time that
person uploads something private, so people who only search don't get empty folders.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.services.auth import UID_PATTERN
from app.services.faq import FaqBank
from app.services.images import ImageStore
from app.services.learning import Learned, Wordings
from app.services.library import RecipeLibrary
from app.services.recipe_index import EmbedFn, RecipeIndex

log = logging.getLogger(__name__)

SHARED = "shared"
Visibility = Literal["shared", "private"]


@dataclass
class Space:
    key: str                  # "shared" or "users/<uid>": the folder under recipes/ and data/
    library: RecipeLibrary
    index: RecipeIndex
    faq: FaqBank              # ready-made questions and answers for its recipes (Ask)
    images: ImageStore        # a picture per recipe (media/<key>/)

    @property
    def is_shared(self) -> bool:
        return self.key == SHARED


class Libraries:
    def __init__(self, recipes_root: Path, data_root: Path, embed: EmbedFn, media_root: Path | None = None,
                 **library_options):
        self.recipes_root = recipes_root
        self.data_root = data_root
        self.media_root = media_root or data_root.parent / "media"
        self.embed = embed
        self.library_options = library_options   # converter / ai_ready overrides (tests)
        self._spaces: dict[str, Space] = {}
        self.shared = self._space(SHARED)

    def _space(self, key: str) -> Space:
        if key not in self._spaces:
            library = RecipeLibrary(self.recipes_root / key, self.data_root / key, **self.library_options)
            index = RecipeIndex(self.data_root / key / "index.json", self.embed)
            data = self.data_root / key
            faq = FaqBank(data, self.embed, Learned(data / "learned.json"), Wordings(data / "wordings.json"))
            self._spaces[key] = Space(key, library, index, faq, ImageStore(self.media_root / key, key))
        return self._spaces[key]

    @staticmethod
    def _user_key(uid: str) -> str:
        if not UID_PATTERN.fullmatch(uid):   # it becomes a folder name
            raise ValueError("bad user id")
        return f"users/{uid}"

    def private(self, uid: str, create: bool = False) -> Space | None:
        """A person's own library; None if they have none yet (unless create=True)."""
        key = self._user_key(uid)
        if key in self._spaces or create or (self.recipes_root / key).is_dir():
            return self._space(key)
        return None

    def visible_to(self, uid: str) -> list[Space]:
        """What a person can see: the shared library, then their own."""
        own = self.private(uid)
        return [self.shared, own] if own else [self.shared]

    def for_upload(self, uid: str, visibility: Visibility) -> Space:
        return self.shared if visibility == "shared" else self.private(uid, create=True)

    def all_spaces(self) -> list[Space]:
        users_dir = self.recipes_root / "users"
        if users_dir.is_dir():
            for folder in users_dir.iterdir():
                if folder.is_dir() and UID_PATTERN.fullmatch(folder.name):
                    self._space(f"users/{folder.name}")
        return list(self._spaces.values())

    async def watch(self, interval_seconds: float) -> None:
        """Scan every library's folder forever (a background task while the app runs). The first scan
        after a start also retries files that failed before (e.g. after an update that can read them
        without AI)."""
        first = True
        while True:
            for space in self.all_spaces():
                try:
                    await space.library.scan(retry_failed=first)
                    space.images.prune({r.id for r in space.library.list_recipes()})   # pictures of removed recipes
                except Exception:   # one bad library must not stop the others
                    log.exception("Scan of %s failed", space.key)
            first = False
            await asyncio.sleep(interval_seconds)
