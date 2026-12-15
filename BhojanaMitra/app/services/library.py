"""The recipe library: watches the recipes folder and keeps the converted recipes in sync with it.

  recipes/                 recipe files; uploads from the web page land in recipes/uploads/,
                           and files can also be dropped here directly (sub-folders are fine)
  data/files.json          which files were processed, their fingerprint and result
  data/recipes/<id>.json   one converted recipe per file

On every scan:
  - a new file is converted by AI,
  - a changed file is converted again (its old recipes are replaced),
  - a deleted file's recipes are removed,
  - an unchanged file is skipped (no AI cost).
Without an AI key, files simply wait and are converted once a key is added.
A file that failed is retried when it changes, on "Try again", or by itself every RETRY_FAILED_AFTER
(not on every scan, to avoid paying for the same failure every few seconds). That way files that
failed because the AI's daily allowance ran out are converted once it's back.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable

from app.models import FileRecord, Recipe, RecipeDraft
from app.services.ai import ai_available
from app.services.converter import CONVERTER_VERSION, convert_file
from app.services.errors import AIError
from app.services.reader import TEXT_TYPES, UnsupportedFile, check_upload, is_supported

log = logging.getLogger(__name__)

Converter = Callable[[Path], Awaitable[tuple[list[RecipeDraft], str]]]
SETTLE_SECONDS = 2.0      # a file modified this recently may still be copying; pick it up next scan
IGNORED_PREFIXES = (".", "~$", "~")   # hidden files, Office lock files, editor temp files
UPLOAD_SUBFOLDER = "uploads"          # files uploaded from the web page go to recipes/uploads/
RETRY_FAILED_AFTER = 2 * 3600         # seconds before a failed file is tried again by itself


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:60].strip("-") or "recipe"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, data) -> None:
    """Write via a temp file so a crash never leaves half a file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


class RecipeLibrary:
    def __init__(self, recipes_dir: Path, data_dir: Path, converter: Converter = convert_file,
                 ai_ready: Callable[[], bool] = ai_available, converter_version: int = CONVERTER_VERSION):
        self.recipes_dir = recipes_dir
        self.recipes_out = data_dir / "recipes"
        self.manifest_path = data_dir / "files.json"
        self.converter = converter
        self.ai_ready = ai_ready
        self.converter_version = converter_version
        self.waiting: list[str] = []           # files waiting for an AI key to be set up
        self.pending: set[str] = set()         # uploaded files not converted yet
        self._uploaders: dict[str, str] = {}   # uploaded file -> user id, until it's converted
        self.recipes_dir.mkdir(parents=True, exist_ok=True)
        self.recipes_out.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()
        self.working_on: str | None = None     # file being converted right now (shown in the UI)
        self.last_scan: str | None = None
        self._records: dict[str, FileRecord] = self._load_manifest()

    # ---------- reading ----------

    def _load_manifest(self) -> dict[str, FileRecord]:
        if not self.manifest_path.exists():
            return {}
        try:
            raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            return {item["file"]: FileRecord.model_validate(item) for item in raw}
        except (ValueError, KeyError) as exc:
            log.warning("Couldn't read %s (%s); every file will be converted again", self.manifest_path, exc)
            return {}

    def _save_manifest(self) -> None:
        records = sorted(self._records.values(), key=lambda r: r.file.lower())
        _write_json(self.manifest_path, [r.model_dump() for r in records])

    def list_recipes(self) -> list[Recipe]:
        recipes = []
        for path in self.recipes_out.glob("*.json"):
            try:
                recipes.append(Recipe.model_validate_json(path.read_text(encoding="utf-8")))
            except ValueError as exc:
                log.warning("Skipping unreadable recipe %s: %s", path.name, exc)
        return sorted(recipes, key=lambda r: r.title.lower())

    def get_recipe(self, recipe_id: str) -> Recipe | None:
        if not re.fullmatch(r"[a-z0-9-]+", recipe_id):
            return None
        path = self.recipes_out / f"{recipe_id}.json"
        if not path.exists():
            return None
        return Recipe.model_validate_json(path.read_text(encoding="utf-8"))

    def uploaded_by(self, source_file: str) -> str | None:
        record = self._records.get(source_file)
        return record.uploaded_by if record else None

    def file_records(self) -> list[FileRecord]:
        return sorted(self._records.values(), key=lambda r: r.file.lower())

    # ---------- scanning ----------

    def _current_files(self) -> dict[str, Path]:
        files = {}
        for path in self.recipes_dir.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(self.recipes_dir)
            if any(part.startswith(IGNORED_PREFIXES) for part in relative.parts) or path.suffix == ".tmp":
                continue
            files[relative.as_posix()] = path
        return files

    def _remove_recipes(self, recipe_ids: list[str]) -> None:
        for recipe_id in recipe_ids:
            (self.recipes_out / f"{recipe_id}.json").unlink(missing_ok=True)

    def _unique_id(self, title: str, taken: set[str]) -> str:
        base = slugify(title)
        candidate, number = base, 2
        while candidate in taken:
            candidate, number = f"{base}-{number}", number + 1
        return candidate

    async def _process(self, name: str, path: Path, sha256: str) -> FileRecord:
        old = self._records.get(name)
        old_ids = old.recipe_ids if old else []
        if not is_supported(path):
            self._remove_recipes(old_ids)
            return FileRecord(file=name, sha256=sha256, status="unsupported", processed_at=now_iso(),
                              error=f"{path.suffix or 'This file type'} isn't supported yet")
        self.working_on = name
        try:
            drafts, model = await self.converter(path)
        except (UnsupportedFile, AIError) as exc:
            # Keep the recipes from the last good conversion until a new one succeeds.
            return FileRecord(file=name, sha256=sha256, status="failed", recipe_ids=old_ids,
                              error=str(exc), processed_at=now_iso())
        finally:
            self.working_on = None

        self._remove_recipes(old_ids)
        if not drafts:
            return FileRecord(file=name, sha256=sha256, status="no_recipe", processed_at=now_iso(),
                              error="No recipe found in this file")
        taken = {p.stem for p in self.recipes_out.glob("*.json")}
        ids = []
        for draft in drafts:
            recipe_id = self._unique_id(draft.title, taken)
            taken.add(recipe_id)
            recipe = Recipe(**draft.model_dump(), id=recipe_id, source_file=name,
                            converted_at=now_iso(), converted_by=model)
            _write_json(self.recipes_out / f"{recipe_id}.json", recipe.model_dump())
            ids.append(recipe_id)
        log.info("Converted %s -> %s", name, ", ".join(ids))
        return FileRecord(file=name, sha256=sha256, status="converted", recipe_ids=ids, processed_at=now_iso())

    def _convert_needed(self, name: str, sha256: str, retry_failed: bool) -> bool:
        old = self._records.get(name)
        up_to_date = (old and old.sha256 == sha256
                      and (old.converter_version == self.converter_version or old.status == "unsupported"))
        if not up_to_date:
            return True
        if old.status != "failed":
            return False
        return retry_failed or self._failed_long_ago(old)

    @staticmethod
    def _failed_long_ago(record: FileRecord) -> bool:
        try:
            failed_at = datetime.fromisoformat(record.processed_at)
        except ValueError:
            return True
        return (datetime.now(timezone.utc) - failed_at).total_seconds() > RETRY_FAILED_AFTER

    async def _convert_and_record(self, name: str, path: Path, sha256: str) -> FileRecord:
        old = self._records.get(name)
        record = await self._process(name, path, sha256)
        record.converter_version = self.converter_version
        record.uploaded_by = self._uploaders.pop(name, None) or (old.uploaded_by if old else None)
        self._records[name] = record
        self._save_manifest()   # save after each file so progress survives a restart
        return record

    # ---------- uploads ----------

    def save_upload(self, original_name: str, data: bytes, uploaded_by: str | None = None) -> str:
        """Store an uploaded file in <recipes folder>/uploads/ and return its name inside that folder.

        Raises UnsupportedFile for a type we can't read, an empty file or one that's too big.
        Uploading the same content again returns the earlier file instead of storing a copy.
        `uploaded_by` (a user id) is kept in the file list so shared recipes can be traced back.
        """
        suffix = Path(original_name).suffix.lower()
        check_upload(suffix, len(data))
        sha256 = hashlib.sha256(data).hexdigest()
        for record in self._records.values():
            if record.sha256 == sha256 and (self.recipes_dir / record.file).is_file():
                return record.file

        folder = self.recipes_dir / UPLOAD_SUBFOLDER
        folder.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^A-Za-z0-9_-]+", "-", Path(original_name).stem).strip("-_")[:60] or "recipe"
        candidate, number = f"{stem}{suffix}", 2
        while (folder / candidate).exists():
            candidate, number = f"{stem}-{number}{suffix}", number + 1
        temp = folder / f".{candidate}.uploading"   # dot prefix: the folder watcher ignores it
        temp.write_bytes(data)
        temp.replace(folder / candidate)
        name = f"{UPLOAD_SUBFOLDER}/{candidate}"
        self.pending.add(name)
        if uploaded_by:
            self._uploaders[name] = uploaded_by
        log.info("Saved upload %s as %s", original_name, name)
        return name

    async def convert_now(self, name: str, retry_failed: bool = False) -> None:
        """Convert one file right away (used for uploads) instead of waiting for the next scan."""
        try:
            async with self._lock:
                path = self.recipes_dir / name
                if not path.is_file():
                    return
                sha256 = await asyncio.to_thread(_sha256, path)
                if self._convert_needed(name, sha256, retry_failed):
                    await self._convert_and_record(name, path, sha256)
        finally:
            self.pending.discard(name)

    async def add_written(self, name: str, text: str, draft: RecipeDraft, model: str) -> Recipe:
        """Add a recipe that was written (not read from a file): `text` is saved as `name` so it can be
        read, edited or deleted like any recipe file, and `draft` is recorded as its recipe straight
        away, so it isn't converted again (no second AI call)."""
        async with self._lock:
            path = self.recipes_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_name(f".{path.name}.writing")   # dot prefix: the folder watcher ignores it
            temp.write_text(text, encoding="utf-8")
            temp.replace(path)
            old = self._records.get(name)
            self._remove_recipes(old.recipe_ids if old else [])
            taken = {p.stem for p in self.recipes_out.glob("*.json")}
            recipe = Recipe(**draft.model_dump(), id=self._unique_id(draft.title, taken), source_file=name,
                            converted_at=now_iso(), converted_by=model)
            _write_json(self.recipes_out / f"{recipe.id}.json", recipe.model_dump())
            self._records[name] = FileRecord(file=name, sha256=await asyncio.to_thread(_sha256, path),
                                             status="converted", recipe_ids=[recipe.id], processed_at=now_iso(),
                                             converter_version=self.converter_version)
            self._save_manifest()
            log.info("Added written recipe %s -> %s", name, recipe.id)
            return recipe

    async def remove_file(self, name: str) -> bool:
        """Delete a recipe file and its recipes now (rather than at the next scan)."""
        async with self._lock:
            record = self._records.pop(name, None)
            (self.recipes_dir / name).unlink(missing_ok=True)
            if record is None:
                return False
            self._remove_recipes(record.recipe_ids)
            self._save_manifest()
            return True

    def file_state(self, name: str) -> tuple[str, FileRecord | None]:
        """-> ("reading", None) while a file waits or is being converted, else (status, record)."""
        record = self._records.get(name)
        if name in self.pending or name == self.working_on or record is None:
            return "reading", None
        return record.status, record

    async def scan(self, retry_failed: bool = False) -> dict:
        """Bring the converted recipes in line with the folder. Returns counts of what changed."""
        summary = {"new": 0, "updated": 0, "removed": 0, "failed": 0, "waiting": 0}
        async with self._lock:
            current = self._current_files()
            ai_ready = self.ai_ready()
            waiting: list[str] = []

            for name in [n for n in self._records if n not in current]:
                self._remove_recipes(self._records.pop(name).recipe_ids)
                summary["removed"] += 1
                log.info("Removed recipes of deleted file %s", name)

            for name, path in sorted(current.items()):
                try:
                    if time.time() - path.stat().st_mtime < SETTLE_SECONDS:
                        continue   # still being written
                    sha256 = await asyncio.to_thread(_sha256, path)
                except OSError:
                    continue       # locked or vanished mid-scan; try next time
                old = self._records.get(name)
                if not self._convert_needed(name, sha256, retry_failed):
                    continue
                if not ai_ready and is_supported(path) and path.suffix.lower() not in TEXT_TYPES:
                    waiting.append(name)   # converted automatically once an AI key is added
                    continue                # (text files are tried anyway: code may read them without AI)
                record = await self._convert_and_record(name, path, sha256)
                if record.status == "failed":
                    summary["failed"] += 1
                else:
                    summary["updated" if old else "new"] += 1

            if summary["removed"]:
                self._save_manifest()
            self.waiting = waiting
            summary["waiting"] = len(waiting)
            self.last_scan = now_iso()
        return summary

    async def watch(self, interval_seconds: float) -> None:
        """Scan the folder forever (runs as a background task while the app is up)."""
        while True:
            try:
                await self.scan()
            except Exception:  # never let one bad scan stop the watcher
                log.exception("Recipe folder scan failed")
            await asyncio.sleep(interval_seconds)
