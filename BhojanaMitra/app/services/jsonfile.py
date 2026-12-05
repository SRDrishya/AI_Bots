"""A small JSON file read and written whole, safely across threads (atomic replace on write)."""
from __future__ import annotations

import json
import threading
from pathlib import Path


class JsonFile:
    def __init__(self, path: Path, empty):
        self.path = path
        self._empty = empty   # what read() returns when there's no file yet, e.g. list or dict
        self.lock = threading.RLock()

    def read(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return self._empty()

    def write(self, data) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        temp.replace(self.path)

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)
