"""Turns Gmail messages into deduplicated transactions in transactions.json."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from app.ai import AIExtractor
from app.categories import OTHER, Categories
from app.config import IST
from app.dedupe import add_with_dedupe
from app.gmail import GmailClient, GmailError
from app.parser import brand_name, classify_source, detect_bank, extract_merchant, parse_email
from app.storage import STATE, TRANSACTIONS, Storage

log = logging.getLogger(__name__)

POLL_OVERLAP = timedelta(hours=1)    # re-check a little before the last poll; processed ids prevent repeats
FIRST_POLL_LOOKBACK = timedelta(days=1)
AI_CONCURRENCY = 4
MAX_PROCESSED_IDS = 50_000


def ist_range(start: date, end: date) -> tuple[datetime, datetime]:
    """Inclusive IST calendar dates -> [start, end) UTC datetimes."""
    begin = datetime.combine(start, time.min, IST)
    finish = datetime.combine(end + timedelta(days=1), time.min, IST)
    return begin.astimezone(timezone.utc), finish.astimezone(timezone.utc)


class SyncService:
    def __init__(self, storage: Storage, gmail: GmailClient, categories: Categories, ai: AIExtractor) -> None:
        self.storage = storage
        self.gmail = gmail
        self.categories = categories
        self.ai = ai
        self._lock = asyncio.Lock()

    def state(self) -> dict[str, Any]:
        state = self.storage.load(STATE, {})
        state.setdefault("processed_ids", [])
        state.setdefault("sent_months", [])
        return state

    @property
    def running(self) -> bool:
        return self._lock.locked()

    async def sync_range(self, start: datetime, end: datetime, *, poll: bool = False,
                         rescan: bool = False) -> dict[str, Any]:
        """Read spending emails received in [start, end). `rescan=True` re-reads emails already read and
        replaces the spendings in that range (use it after the reading rules improve)."""
        if self._lock.locked():
            raise GmailError("A sync is already running; try again in a moment")
        async with self._lock:
            state = self.state()
            processed = set() if rescan else set(state["processed_ids"])
            messages = await self.gmail.fetch_messages(start, end, processed)
            messages.sort(key=lambda m: m["received_at"])
            stats = {"emails_checked": len(messages), "added": 0, "merged": 0, "ignored": 0,
                     "read_by_ai": 0, "unreadable": 0}

            results = await self._parse_all(messages, stats)
            transactions = self.storage.load(TRANSACTIONS, [])
            if rescan:
                transactions = [t for t in transactions
                                if not start <= datetime.fromisoformat(t["date"]) < end]
            for message, txn in results:
                if not txn:  # None = not spending, False = retry later
                    continue
                if add_with_dedupe(transactions, txn):
                    stats["merged"] += 1
                else:
                    stats["added"] += 1
            transactions.sort(key=lambda t: t["date"], reverse=True)
            self.storage.save(TRANSACTIONS, transactions)

            done = [m["id"] for m, txn in results if txn is not False]  # False = retry later
            state = self.state()  # re-read: a report may have been sent while Gmail was being read
            state["processed_ids"] = list(dict.fromkeys(state["processed_ids"] + done))[-MAX_PROCESSED_IDS:]
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            if poll:
                state["last_polled_at"] = now
            state["last_sync"] = dict(stats, finished_at=now, start=start.isoformat(timespec="seconds"),
                                      end=end.isoformat(timespec="seconds"), kind="poll" if poll else "range")
            self.storage.save(STATE, state)
            return state["last_sync"]

    async def poll(self) -> dict[str, Any]:
        """Incremental sync from the previous poll to now."""
        now = datetime.now(timezone.utc)
        last = self.state().get("last_polled_at")
        start = now - FIRST_POLL_LOOKBACK
        if last:
            try:
                start = datetime.fromisoformat(last) - POLL_OVERLAP
            except ValueError:
                pass
        return await self.sync_range(start, now + timedelta(minutes=1), poll=True)

    async def _parse_all(self, messages: list[dict[str, Any]], stats: dict[str, int]) -> list[tuple[dict, Any]]:
        """Each result is (message, transaction | None for 'not spending' | False for 'retry later')."""
        names = self.categories.names()
        gate = asyncio.Semaphore(AI_CONCURRENCY)

        async def one(message: dict[str, Any]) -> tuple[dict, Any]:
            result = parse_email(message["sender"], message["subject"], message["text"])
            if result.status == "ignore":
                stats["ignored"] += 1
                return message, None
            if result.status == "spend":
                return message, self._build(message, result.kind, result.amount, result.merchant,
                                            result.source, "", "rules")
            if not self.ai.enabled:
                stats["unreadable"] += 1
                return message, False
            async with gate:
                found = await asyncio.to_thread(self.ai.extract, message["sender"], message["subject"],
                                                message["text"], names)
            if found is None:
                stats["unreadable"] += 1
                return message, False
            if not found:
                stats["ignored"] += 1
                return message, None
            stats["read_by_ai"] += 1
            merchant = brand_name(found["merchant"]) or result.merchant or extract_merchant(message["text"][:800])
            return message, self._build(message, found["kind"], found["amount"], merchant,
                                        result.source, found["category"], "ai")

        return list(await asyncio.gather(*(one(m) for m in messages)))

    def _build(self, message: dict[str, Any], kind: str, amount: float, merchant: str, source: str,
               category: str, parsed_by: str) -> dict[str, Any]:
        if not source:
            source = classify_source(message["sender"])[0]
        when = message["received_at"].astimezone(IST)
        category = category or self.categories.categorize(merchant, f"{message['subject']}\n{message['text'][:800]}")
        if kind == "refund" and merchant:
            category = self._refund_category(merchant) or category
        return {
            "id": f"t_{message['id']}",
            "date": when.isoformat(timespec="seconds"),
            "month": when.strftime("%Y-%m"),
            "kind": kind,
            "amount": amount,
            "merchant": merchant,
            "category": category or OTHER,
            "source": source,
            "bank": detect_bank(message["sender"], source, message["subject"] + "\n" + message["text"]),
            "parsed_by": parsed_by,
            "sources": [{"message_id": message["id"], "sender": message["sender"], "subject": message["subject"],
                         "source": source, "url": message["url"]}],
        }

    def _refund_category(self, merchant: str) -> str:
        """A refund goes to the category of the latest purchase from the same merchant."""
        name = merchant.lower()
        for txn in self.storage.load(TRANSACTIONS, []):  # newest first
            other = (txn.get("merchant") or "").lower()
            if txn["kind"] == "debit" and other and (name in other or other in name):
                return txn["category"]
        return ""
