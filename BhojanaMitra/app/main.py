"""FastAPI app: JSON API under /api plus the single-page UI at /.

The assistant will grow in parts (recipe search over saved recipes with RAG, cook-along steps,
kitchen timers, pantry). Each part gets its own module under app/ and its own /api routes;
recipe search is one part of the app, not the whole app.
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import STATIC_DIR

app = FastAPI(title="BhojanaMitra")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "app": "BhojanaMitra"}


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
