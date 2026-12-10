"""A picture for every recipe: a real photo, picked from openly licensed photos or uploaded.

  media/shared/<recipe id>-<version>.webp       pictures of shared recipes
  media/users/<uid>/<recipe id>-<version>.webp  pictures of someone's private recipes
  media/.../images.json                         which picture each recipe has, where it came from,
                                                and the credit its licence asks for

(Not inside recipes/: the recipe watcher would take any photo there for a recipe to read.)

  - Openverse (openverse.org: Creative Commons photos from Flickr, Wikimedia and others; free, no
    key) is searched by the recipe's name; a person picks the right photo (admins for shared
    recipes, owners for their own). The photo is downloaded once and kept with its credit
    ("Photo: <creator>, CC BY 2.0"), which the page shows under it as the licence requires.
  - Or a photo is uploaded from the person's own phone or computer.
  - Pictures are stored as WebP, at most MAX_SIDE pixels wide, so pages stay quick.
  - The page loads them from signed addresses (/media/...?sig=...): an <img> can't send the sign-in
    token, and the signature means nobody can guess the address of someone's private recipe picture.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import logging
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.models import Recipe
from app.services.jsonfile import JsonFile

log = logging.getLogger(__name__)

MAX_SIDE = 1024
WEBP_QUALITY = 80
MAX_PHOTO_BYTES = 8 * 1024 * 1024
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}


class BadPhoto(ValueError):
    """The upload isn't a usable picture. `reason`: not_an_image | too_big."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def to_webp(data: bytes) -> bytes:
    """Any picture -> WebP, at most MAX_SIDE wide/high. Raises BadPhoto if it isn't a picture."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    if len(data) > MAX_PHOTO_BYTES:
        raise BadPhoto("too_big")
    try:
        with Image.open(io.BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")   # phone photos: the right way up
            image.thumbnail((MAX_SIDE, MAX_SIDE))
            out = io.BytesIO()
            image.save(out, "WEBP", quality=WEBP_QUALITY)
            return out.getvalue()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise BadPhoto("not_an_image") from exc


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Signer:
    """Signs picture addresses with a secret kept in data/ (made on first use)."""

    def __init__(self, secret_path: Path):
        self.secret_path = secret_path
        self._secret: bytes | None = None
        self._lock = threading.Lock()

    def _key(self) -> bytes:
        with self._lock:
            if self._secret is None:
                if self.secret_path.exists():
                    self._secret = bytes.fromhex(self.secret_path.read_text().strip())
                else:
                    self._secret = secrets.token_bytes(32)
                    self.secret_path.parent.mkdir(parents=True, exist_ok=True)
                    self.secret_path.write_text(self._secret.hex())
            return self._secret

    def sign(self, path: str) -> str:
        return hmac.new(self._key(), path.encode("utf-8"), hashlib.sha256).hexdigest()[:24]

    def valid(self, path: str, signature: str) -> bool:
        return hmac.compare_digest(self.sign(path), signature or "")


class ImageStore:
    """Pictures for one library: media/<library key>/."""

    def __init__(self, folder: Path, key: str):
        self.folder = folder
        self.key = key   # "shared" or "users/<uid>": part of the address
        self.index = JsonFile(folder / "images.json", dict)
        # {recipe id: {"file", "source": openverse | photo, "title", "credit", "at"}}

    def entry(self, recipe_id: str) -> dict | None:
        item = self.index.read().get(recipe_id)
        return item if item and item.get("file") else None

    def save(self, recipe: Recipe, webp: bytes, source: str, credit: dict | None = None) -> dict:
        """source: openverse | photo (uploaded). credit: {text, url} for openly licensed photos."""
        version = hashlib.sha256(webp).hexdigest()[:10]
        name = f"{recipe.id}-{version}.webp"
        with self.index.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / name).write_bytes(webp)
            data = self.index.read()
            old = (data.get(recipe.id) or {}).get("file")
            data[recipe.id] = {"file": name, "source": source, "title": recipe.title, "credit": credit,
                               "at": _now().isoformat(timespec="seconds")}
            self.index.write(data)
            if old and old != name:
                (self.folder / old).unlink(missing_ok=True)
        return data[recipe.id]

    def remove(self, recipe_id: str) -> bool:
        with self.index.lock:
            data = self.index.read()
            item = data.pop(recipe_id, None)
            if item is None:
                return False
            if item.get("file"):
                (self.folder / item["file"]).unlink(missing_ok=True)
            self.index.write(data)
            return True

    def prune(self, recipe_ids: set[str]) -> None:
        """Forget pictures of recipes that no longer exist."""
        for recipe_id in [r for r in self.index.read() if r not in recipe_ids]:
            self.remove(recipe_id)

    def path_of(self, name: str) -> Path | None:
        """The file for an address, only if it's one of this library's pictures."""
        if "/" in name or "\\" in name or not name.endswith(".webp"):
            return None
        path = self.folder / name
        return path if path.is_file() else None


# ---------- openly licensed photos (Openverse) ----------

OPENVERSE = "https://api.openverse.org/v1/images/"
USER_AGENT = "BhojanaMitra/1.0 (recipe app)"   # generic: nothing about who runs it
SEARCH_RESULTS = 18
DOWNLOAD_TIMEOUT = 25.0

LICENCE_NAMES = {"by": "CC BY", "by-sa": "CC BY-SA", "by-nd": "CC BY-ND", "by-nc": "CC BY-NC", "by-nc-sa": "CC BY-NC-SA",
                 "by-nc-nd": "CC BY-NC-ND", "cc0": "CC0", "pdm": "Public domain"}


class PhotoSearchError(Exception):
    """Openverse couldn't be reached or didn't answer properly."""


def search_query(title: str) -> str:
    """'Lemon Rice (Chitranna)' -> 'Lemon Rice Chitranna'"""
    return " ".join(title.replace("(", " ").replace(")", " ").split())


def search_queries(title: str) -> list[str]:
    """Ways to search for a dish, most exact first. Openverse needs every word to match, so shorter
    forms are tried when a search finds nothing: 'Lemon Rice (Chitranna)' -> 'Lemon Rice Chitranna',
    'Lemon Rice', 'Chitranna', 'Rice food'; 'Drumstick Sambar' -> 'Drumstick Sambar', 'Sambar food'."""
    import re   # noqa: PLC0415

    plain = " ".join(re.sub(r"\(.*?\)", " ", title).split())
    inner = [" ".join(n.split()) for n in re.findall(r"\((.*?)\)", title)]
    words = plain.split()
    # The dish type is usually last ("Sambar"); alone it can mean other things (sambar deer), so "food" is added.
    tails = [f"{' '.join(words[i:])} food" for i in range(1, len(words))]
    return list(dict.fromkeys(q for q in [search_query(title), plain, *inner, *tails] if q))


async def search_photos_for(title: str, search=None) -> tuple[str, list[dict]]:
    """Search by the recipe's name, trying shorter forms until something is found. -> (query, results)"""
    search = search or search_photos
    queries = search_queries(title)
    for query in queries:
        results = await search(query)
        if results:
            return query, results
    return queries[0], []


def credit_of(item: dict) -> dict:
    """{text, url}: what the licence asks to show, e.g. 'Photo: avlxyz, CC BY-SA 2.0'."""
    licence = LICENCE_NAMES.get(item.get("license") or "", (item.get("license") or "").upper())
    version = item.get("license_version") or ""
    licence = f"{licence} {version}".strip() if licence not in ("CC0", "Public domain") else licence
    creator = item.get("creator") or "unknown"
    return {"text": f"Photo: {creator}, {licence}", "url": item.get("foreign_landing_url") or item.get("license_url")}


def _result(item: dict) -> dict:
    return {"id": item["id"], "title": item.get("title") or "", "thumbnail": item.get("thumbnail"),
            "credit": credit_of(item), "width": item.get("width"), "height": item.get("height")}


async def search_photos(query: str, client=None) -> list[dict]:
    """Photos for a dish name: [{id, title, thumbnail, credit, width, height}]."""
    import httpx   # noqa: PLC0415

    params = {"q": query, "page_size": SEARCH_RESULTS, "mature": "false", "category": "photograph"}
    try:
        async with (client or httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT})) as http:
            response = await http.get(OPENVERSE, params=params)
            response.raise_for_status()
            items = response.json().get("results", [])
    except (httpx.HTTPError, ValueError) as exc:
        raise PhotoSearchError(str(exc)[:200]) from exc
    return [_result(item) for item in items if item.get("id") and item.get("url")]


async def fetch_photo(photo_id: str, client=None) -> tuple[bytes, dict]:
    """Download one Openverse photo by its id. -> (image bytes, credit). The address comes from
    Openverse itself, never from the page, so the server only downloads what Openverse lists."""
    import httpx   # noqa: PLC0415

    if not photo_id or not all(c.isalnum() or c == "-" for c in photo_id) or len(photo_id) > 64:
        raise PhotoSearchError("bad photo id")
    try:
        async with (client or httpx.AsyncClient(timeout=DOWNLOAD_TIMEOUT, follow_redirects=True,
                                                headers={"User-Agent": USER_AGENT})) as http:
            details = await http.get(f"{OPENVERSE}{photo_id}/")
            details.raise_for_status()
            item = details.json()
            url = item.get("url") or ""
            if not url.startswith(("https://", "http://")):
                raise PhotoSearchError("no photo address")
            async with http.stream("GET", url) as response:
                response.raise_for_status()
                chunks, size = [], 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_PHOTO_BYTES:   # too big to be worth shrinking
                        raise PhotoSearchError("photo too big")
                    chunks.append(chunk)
    except (httpx.HTTPError, ValueError) as exc:
        raise PhotoSearchError(str(exc)[:200]) from exc
    return b"".join(chunks), credit_of(item)
