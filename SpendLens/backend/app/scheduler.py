"""Background loop: poll Gmail every POLL_MINUTES and send the month-end email on the last day."""
from __future__ import annotations

import asyncio
import calendar
import logging
from datetime import datetime, timezone
from typing import Any

from app.config import IST
from app.gmail import GmailClient, GmailError
from app.reports import Reports
from app.storage import STATE
from app.sync import SyncService

log = logging.getLogger(__name__)

TICK_SECONDS = 300


def is_month_end_due(now_ist: datetime, hour: int) -> bool:
    last_day = calendar.monthrange(now_ist.year, now_ist.month)[1]
    return now_ist.day == last_day and now_ist.hour >= hour


class Scheduler:
    def __init__(self, sync: SyncService, gmail: GmailClient, reports: Reports, poll_minutes: int,
                 month_end_hour: int) -> None:
        self.sync = sync
        self.gmail = gmail
        self.reports = reports
        self.poll_minutes = poll_minutes
        self.month_end_hour = month_end_hour
        self.last_poll: datetime | None = None
        self.last_error = ""
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def status(self) -> dict[str, Any]:
        next_poll = None
        if self.last_poll:
            next_poll = (self.last_poll.timestamp() + self.poll_minutes * 60)
        return {"poll_minutes": self.poll_minutes, "month_end_hour": self.month_end_hour,
                "next_poll_at": datetime.fromtimestamp(next_poll, timezone.utc).isoformat(timespec="seconds")
                if next_poll else None, "last_error": self.last_error}

    async def _run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # keep the loop alive whatever happens
                log.exception("Scheduler tick failed")
            await asyncio.sleep(TICK_SECONDS)

    async def tick(self, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        if not self.gmail.status()["connected"]:
            return
        due_poll = self.last_poll is None or (now - self.last_poll).total_seconds() >= self.poll_minutes * 60
        if due_poll and not self.sync.running:
            self.last_poll = now
            try:
                await self.sync.poll()
                self.last_error = ""
            except GmailError as exc:
                self.last_error = str(exc)
                log.warning("Gmail poll failed: %s", exc)
        await self._month_end(now)

    async def _month_end(self, now: datetime) -> None:
        now_ist = now.astimezone(IST)
        if not is_month_end_due(now_ist, self.month_end_hour):
            return
        month = now_ist.strftime("%Y-%m")
        state = self.sync.state()
        if month in state["sent_months"]:
            return
        try:
            await self.send_report(month)
        except GmailError as exc:
            self.last_error = f"Month-end email failed: {exc}"
            log.warning("Month-end email failed: %s", exc)

    async def send_report(self, month: str) -> str:
        subject, body, text = self.reports.email_report(month)
        sent_to = await self.gmail.send_to_self(subject, body, text)
        state = self.sync.state()
        if month not in state["sent_months"]:
            state["sent_months"].append(month)
            self.sync.storage.save(STATE, state)
        return sent_to
