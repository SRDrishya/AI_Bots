"""Semantic index over the saved recipes (the retrieval part of RAG).

Each recipe becomes one short document (title, description, cuisine, tags, ingredient names),
embedded with a small local model (BAAI/bge-small-en-v1.5 via fastembed: free, no API key, no
quota; downloaded once, ~70 MB, into data/models). Each library keeps its vectors in its own
index.json (data/shared/, data/users/<uid>/) with a hash of each document, so only new or changed
recipes are embedded again.

If the model can't be loaded (e.g. no internet on the very first run), search still works with
name and ingredient matching; only "find similar" results are missing.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from pathlib import Path
from typing import Callable

import numpy as np

from app.models import Recipe

log = logging.getLogger(__name__)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")   # harmless Windows warning from the download

MODEL_NAME = "BAAI/bge-small-en-v1.5"
# (texts, is_query) -> one unit-length vector per text. Injectable so tests don't need the model.
EmbedFn = Callable[[list[str], bool], np.ndarray]


def recipe_document(recipe: Recipe) -> str:
    parts = [recipe.title, recipe.description or "", recipe.cuisine or "", ", ".join(recipe.tags),
             "Ingredients: " + ", ".join(i.name for i in recipe.ingredients)]
    return ". ".join(p for p in parts if p)


def local_embedder(models_dir: Path) -> EmbedFn:
    """The local model, loaded on first use and shared by every index (one copy in memory).
    Returns None from then on if it can't be loaded."""
    state = {"model": None, "broken": False}
    lock = threading.Lock()

    def embed(texts: list[str], is_query: bool) -> np.ndarray | None:
        if state["broken"]:
            return None
        try:
            with lock:
                if state["model"] is None:
                    from fastembed import TextEmbedding

                    state["model"] = TextEmbedding(MODEL_NAME, cache_dir=str(models_dir))
            model = state["model"]
            vectors = model.query_embed(texts) if is_query else model.embed(texts)
            return np.array(list(vectors), dtype=np.float32)
        except Exception:
            log.exception("Recipe search model couldn't be loaded; similar-recipe search is off")
            state["broken"] = True
            return None

    return embed


class RecipeIndex:
    """Vectors for one library (the shared one, or one person's), stored at `path`."""

    def __init__(self, path: Path, embed: EmbedFn):
        self.path = path
        self._embed = embed
        self._lock = threading.Lock()
        self._vectors: dict[str, np.ndarray] = {}
        self._hashes: dict[str, str] = {}
        self._load()

    # ---------- storage ----------

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if raw.get("model") != MODEL_NAME:
                return   # different model: vectors aren't comparable, rebuild
            for recipe_id, item in raw["recipes"].items():
                self._hashes[recipe_id] = item["hash"]
                self._vectors[recipe_id] = np.array(item["vector"], dtype=np.float32)
        except (ValueError, KeyError) as exc:
            log.warning("Rebuilding the recipe index (%s)", exc)
            self._vectors.clear()
            self._hashes.clear()

    def _save(self) -> None:
        data = {"model": MODEL_NAME, "recipes": {
            rid: {"hash": self._hashes[rid], "vector": [round(float(x), 6) for x in vec]}
            for rid, vec in self._vectors.items()}}
        temp = self.path.with_suffix(".json.tmp")
        temp.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(data), encoding="utf-8")
        temp.replace(self.path)

    # ---------- public ----------

    def sync(self, recipes: list[Recipe]) -> None:
        """Embed new or changed recipes and drop deleted ones. Cheap when nothing changed."""
        with self._lock:
            documents = {r.id: recipe_document(r) for r in recipes}
            hashes = {rid: hashlib.sha256(doc.encode("utf-8")).hexdigest()[:16] for rid, doc in documents.items()}
            stale = [rid for rid in hashes if self._hashes.get(rid) != hashes[rid]]
            removed = [rid for rid in self._vectors if rid not in hashes]
            if not stale and not removed:
                return
            for rid in removed:
                self._vectors.pop(rid, None)
                self._hashes.pop(rid, None)
            if stale:
                vectors = self._embed([documents[rid] for rid in stale], is_query=False)
                if vectors is None:
                    return
                for rid, vector in zip(stale, vectors):
                    self._vectors[rid] = vector
                    self._hashes[rid] = hashes[rid]
                log.info("Recipe index: embedded %d recipe(s)", len(stale))
            self._save()

    def similarities(self, query: str, recipes: list[Recipe]) -> dict[str, float]:
        """Cosine similarity of the query to each recipe (0..1); empty if the model isn't available."""
        if not query.strip() or not recipes:
            return {}
        self.sync(recipes)
        query_vector = self._embed([query], is_query=True)
        if query_vector is None:
            return {}
        ids = [r.id for r in recipes if r.id in self._vectors]
        if not ids:
            return {}
        matrix = np.stack([self._vectors[rid] for rid in ids])
        scores = matrix @ query_vector[0]
        return {rid: float(score) for rid, score in zip(ids, scores)}
