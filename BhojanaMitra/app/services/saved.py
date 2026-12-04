"""Shared-library recipes a person saved to their own "My recipes".

Kept per person in data/users/<uid>/saved.json as a list of shared recipe ids. Recipes in a person's
private library are theirs already, so only shared recipes are saved.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from app.services.auth import UID_PATTERN


class SavedRecipes:
    def __init__(self, data_root: Path):
        self.data_root = data_root
        self._lock = threading.Lock()

    def _path(self, uid: str) -> Path:
        if not UID_PATTERN.fullmatch(uid):   # it becomes a folder name
            raise ValueError("bad user id")
        return self.data_root / "users" / uid / "saved.json"

    def ids(self, uid: str) -> set[str]:
        path = self._path(uid)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return set()
        return {item for item in data if isinstance(item, str)} if isinstance(data, list) else set()

    def set(self, uid: str, recipe_id: str, saved: bool) -> None:
        with self._lock:
            ids = self.ids(uid)
            if (recipe_id in ids) == saved:
                return
            ids = ids | {recipe_id} if saved else ids - {recipe_id}
            path = self._path(uid)
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(sorted(ids), indent=2), encoding="utf-8")
            temp.replace(path)
