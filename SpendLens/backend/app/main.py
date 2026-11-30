from __future__ import annotations

import logging
import re
from contextlib import asynccontextmanager
from datetime import date, timedelta
from urllib.parse import urlencode

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.ai import AIExtractor
from app.categories import CategoryError, Categories
from app.config import BASE_DIR, Settings, load_settings
from app.gmail import GmailClient, GmailError
from app.reports import Reports
from app.scheduler import Scheduler
from app.storage import Storage
from app.sync import SyncService, ist_range

log = logging.getLogger(__name__)
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
MAX_RANGE_DAYS = 3 * 366


class SyncRequest(BaseModel):
    start: date
    end: date
    rescan: bool = False


class CategoryItem(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    keywords: list[str] = []


class CategoriesUpdate(BaseModel):
    categories: list[CategoryItem]
    renames: dict[str, str] = {}


def _check_month(month: str) -> str:
    if not MONTH_RE.match(month):
        raise HTTPException(400, "Month must look like 2026-11")
    return month


def create_app(settings: Settings | None = None, *, gmail: GmailClient | None = None,
               ai: AIExtractor | None = None, start_scheduler: bool = True) -> FastAPI:
    settings = settings or load_settings()
    storage = Storage(settings.data_dir)
    gmail = gmail or GmailClient(storage, settings.google_client_id, settings.google_client_secret,
                                 settings.redirect_base)
    ai = ai or AIExtractor(settings.openai_api_key, settings.openai_model)
    categories = Categories(storage)
    reports = Reports(storage)
    sync = SyncService(storage, gmail, categories, ai)
    scheduler = Scheduler(sync, gmail, reports, settings.poll_minutes, settings.month_end_hour)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if start_scheduler:
            scheduler.start()
        yield
        await scheduler.stop()

    app = FastAPI(title="SpendLens", lifespan=lifespan)

    def frontend_redirect(**params: str) -> RedirectResponse:
        return RedirectResponse(f"{settings.frontend_url.rstrip('/')}/?{urlencode(params)}"
                                if params else settings.frontend_url)

    # ------------------------------------------------------------------ account
    @app.get("/api/status")
    def status() -> dict:
        state = sync.state()
        return {
            "gmail": gmail.status(),
            "ai_enabled": ai.enabled,
            "syncing": sync.running,
            "last_sync": state.get("last_sync"),
            "last_polled_at": state.get("last_polled_at"),
            "sent_months": state["sent_months"],
            "scheduler": scheduler.status(),
        }

    @app.get("/api/oauth/google/start")
    def oauth_start() -> RedirectResponse:
        try:
            return RedirectResponse(gmail.begin_auth())
        except GmailError as exc:
            return frontend_redirect(error=str(exc))

    @app.get("/api/oauth/google/callback")
    async def oauth_callback(code: str = "", state: str = "", error: str = "") -> RedirectResponse:
        if error or not code:
            return frontend_redirect(error=f"Google sign-in was cancelled ({error or 'no code'})")
        try:
            await gmail.finish_auth(code, state)
        except GmailError as exc:
            return frontend_redirect(error=str(exc))
        return frontend_redirect(connected="1")

    @app.post("/api/disconnect")
    def disconnect() -> dict:
        try:
            gmail.disconnect()
        except GmailError as exc:
            raise HTTPException(500, str(exc)) from exc
        return {"ok": True}

    # ------------------------------------------------------------------ syncing
    @app.post("/api/sync")
    async def sync_range(body: SyncRequest) -> dict:
        if body.end < body.start:
            raise HTTPException(400, "End date is before start date")
        if (body.end - body.start).days > MAX_RANGE_DAYS:
            raise HTTPException(400, "Pick a range of at most 3 years")
        if body.start > date.today() + timedelta(days=1):
            raise HTTPException(400, "Start date is in the future")
        start, end = ist_range(body.start, body.end)
        try:
            return await sync.sync_range(start, end, rescan=body.rescan)
        except GmailError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/sync/latest")
    async def sync_latest() -> dict:
        try:
            return await sync.poll()
        except GmailError as exc:
            raise HTTPException(400, str(exc)) from exc

    # ------------------------------------------------------------------ data
    @app.get("/api/months")
    def months() -> dict:
        return {"months": reports.months()}

    @app.get("/api/banks")
    def banks() -> dict:
        return {"banks": reports.banks()}

    @app.get("/api/summary")
    def summary(month: str) -> dict:
        return reports.summary(_check_month(month))

    @app.get("/api/transactions")
    def transactions(month: str = "", category: str = "", merchant: str = "", source: str = "", bank: str = "",
                     min_amount: float | None = Query(None, ge=0), max_amount: float | None = Query(None, ge=0),
                     q: str = "") -> dict:
        if month:
            _check_month(month)
        items = reports.search(month=month, category=category, merchant=merchant, source=source, bank=bank,
                               min_amount=min_amount, max_amount=max_amount, q=q)
        net = sum(t["amount"] if t["kind"] == "debit" else -t["amount"] for t in items)
        return {"transactions": items, "net_total": round(net, 2)}

    @app.get("/api/categories")
    def get_categories() -> dict:
        return {"categories": categories.all()}

    @app.put("/api/categories")
    def put_categories(body: CategoriesUpdate) -> dict:
        try:
            saved = categories.replace_all([c.model_dump() for c in body.categories], body.renames)
        except CategoryError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"categories": saved}

    @app.post("/api/reports/{month}/email")
    async def email_report(month: str) -> dict:
        _check_month(month)
        try:
            sent_to = await scheduler.send_report(month)
        except GmailError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"sent_to": sent_to}

    # ------------------------------------------------------------------ built UI
    dist = BASE_DIR.parent / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(404)
            return FileResponse(dist / "index.html")

    return app
