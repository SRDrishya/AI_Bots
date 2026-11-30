"""Merge the several emails one purchase produces (bank alert + UPI alert + merchant receipt)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

WINDOW = timedelta(hours=3)
# Which source to trust for each field when merging.
AMOUNT_PRIORITY = {"bank": 0, "upi": 1, "merchant": 2, "other": 3}
DETAIL_PRIORITY = {"merchant": 0, "upi": 1, "bank": 2, "other": 3}


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _same_merchant(a: str, b: str) -> bool:
    a, b = a.lower().strip(), b.lower().strip()
    return not a or not b or a in b or b in a


def _close_amounts(a: float, b: float, cross_channel: bool) -> bool:
    # A receipt can differ from the card charge by a rupee or so (₹607.06 receipt, ₹606 charged),
    # so emails from different channels may differ by up to ₹2 or 0.5%.
    tolerance = max(2.0, 0.005 * max(a, b)) if cross_channel else 0.009
    return abs(a - b) <= tolerance


def is_duplicate(existing: dict[str, Any], new: dict[str, Any]) -> bool:
    cross_channel = new["source"] not in {s["source"] for s in existing["sources"]}
    if existing["kind"] != new["kind"] or not _close_amounts(existing["amount"], new["amount"], cross_channel):
        return False
    if abs(_time(existing["date"]) - _time(new["date"])) > WINDOW:
        return False
    # Two emails from the same sender are two real purchases (e.g. two ₹40 teas), not duplicates.
    existing_senders = {s["sender"] for s in existing["sources"]}
    if new["sources"][0]["sender"] in existing_senders:
        return False
    # One payment shows up once per channel (bank alert, UPI app, merchant receipt), each naming the
    # payee differently ("Bundl Technologies" vs "Swiggy"), so a new channel merges on amount + time.
    # Two alerts from the same channel (e.g. two banks) must also agree on the merchant.
    if new["source"] not in {s["source"] for s in existing["sources"]}:
        return True
    return _same_merchant(existing.get("merchant", ""), new.get("merchant", ""))


def merge(existing: dict[str, Any], new: dict[str, Any]) -> None:
    """Fold `new` into `existing` in place."""
    existing["sources"].extend(new["sources"])
    if AMOUNT_PRIORITY[new["source"]] < AMOUNT_PRIORITY[existing["source"]]:
        existing["amount"] = new["amount"]
        existing["date"] = new["date"]
        existing["month"] = new["month"]
        if new.get("bank"):
            existing["bank"] = new["bank"]  # the bank's own alert knows best which bank paid
    if new.get("bank") and not existing.get("bank"):
        existing["bank"] = new["bank"]
    details_from_new = DETAIL_PRIORITY[new["source"]] < DETAIL_PRIORITY[existing["source"]]
    if new.get("merchant") and (details_from_new or not existing.get("merchant")):
        existing["merchant"] = new["merchant"]
    if new.get("category") and new["category"] != "Other" and (
            details_from_new or existing.get("category") in {"", "Other"}):
        existing["category"] = new["category"]
    if AMOUNT_PRIORITY[new["source"]] < AMOUNT_PRIORITY[existing["source"]]:
        existing["source"] = new["source"]


def add_with_dedupe(transactions: list[dict[str, Any]], new: dict[str, Any]) -> bool:
    """Append `new` or merge it into the closest matching transaction. Returns True if it was merged."""
    candidates = [t for t in transactions if is_duplicate(t, new)]
    if not candidates:
        transactions.append(new)
        return False
    best = min(candidates, key=lambda t: (abs(t["amount"] - new["amount"]),
                                          abs(_time(t["date"]) - _time(new["date"]))))
    merge(best, new)
    return True
