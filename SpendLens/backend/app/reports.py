"""Monthly summaries, the filtered spending list, and the month-end email."""
from __future__ import annotations

import calendar
import html
from collections import defaultdict
from datetime import datetime
from typing import Any

from app.parser import bank_from_sender
from app.storage import TRANSACTIONS, Storage

NO_BANK = "Not identified"


def month_label(month: str) -> str:
    year, number = month.split("-")
    return f"{calendar.month_name[int(number)]} {year}"


def inr(amount: float) -> str:
    """₹1,23,456.50 using Indian digit grouping."""
    sign = "-" if amount < 0 else ""
    whole, fraction = f"{abs(amount):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}₹{whole}" + ("" if fraction == "00" else f".{fraction}")


# Older saves used these names; they're now shown under one bank.
BANK_ALIASES = {"SBI Card": "SBI"}


def bank_of(txn: dict[str, Any]) -> str:
    """Saved bank, or (for spendings saved before banks were tracked) the bank that sent an alert."""
    if txn.get("bank"):
        return BANK_ALIASES.get(txn["bank"], txn["bank"])
    for source in txn.get("sources", []):
        # Any sender counts: records saved before .bank.in domains were known are labelled "other".
        name = bank_from_sender(source.get("sender", ""))
        if name:
            return BANK_ALIASES.get(name, name)
    return NO_BANK


class Reports:
    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def transactions(self) -> list[dict[str, Any]]:
        return [dict(txn, bank=bank_of(txn)) for txn in self.storage.load(TRANSACTIONS, [])]

    def banks(self) -> list[str]:
        names = {t["bank"] for t in self.transactions()}
        return sorted(names - {NO_BANK}) + ([NO_BANK] if NO_BANK in names else [])

    def months(self) -> list[str]:
        return sorted({t["month"] for t in self.transactions()}, reverse=True)

    def summary(self, month: str) -> dict[str, Any]:
        """Spend per category = debits minus refunds. Categories netting to <= 0 still show."""
        by_category: dict[str, dict[str, float]] = defaultdict(lambda: {"amount": 0.0, "count": 0})
        by_merchant: dict[str, dict[str, float]] = defaultdict(lambda: {"amount": 0.0, "count": 0})
        by_bank: dict[str, dict[str, float]] = defaultdict(lambda: {"amount": 0.0, "count": 0})
        spent = refunds = 0.0
        count = 0
        for txn in self.transactions():
            if txn["month"] != month:
                continue
            signed = txn["amount"] if txn["kind"] == "debit" else -txn["amount"]
            if txn["kind"] == "debit":
                spent += txn["amount"]
                count += 1
            else:
                refunds += txn["amount"]
            by_category[txn["category"]]["amount"] += signed
            by_category[txn["category"]]["count"] += 1 if txn["kind"] == "debit" else 0
            by_bank[txn["bank"]]["amount"] += signed
            by_bank[txn["bank"]]["count"] += 1 if txn["kind"] == "debit" else 0
            merchant = txn.get("merchant") or "Unknown"
            by_merchant[merchant]["amount"] += signed
            by_merchant[merchant]["count"] += 1 if txn["kind"] == "debit" else 0
        categories = sorted(({"name": k, "amount": round(v["amount"], 2), "count": int(v["count"])}
                             for k, v in by_category.items()), key=lambda c: -c["amount"])
        merchants = sorted(({"name": k, "amount": round(v["amount"], 2), "count": int(v["count"])}
                            for k, v in by_merchant.items() if k != "Unknown" and v["amount"] > 0),
                           key=lambda m: -m["amount"])[:10]
        return {
            "month": month,
            "label": month_label(month),
            "total": round(spent - refunds, 2),
            "spent": round(spent, 2),
            "refunds": round(refunds, 2),
            "count": count,
            "categories": categories,
            "top_merchants": merchants,
            # Identified banks biggest first; "Not identified" always last.
            "banks": sorted(({"name": k, "amount": round(v["amount"], 2), "count": int(v["count"])}
                             for k, v in by_bank.items()), key=lambda b: (b["name"] == NO_BANK, -b["amount"])),
        }

    def search(self, *, month: str = "", category: str = "", merchant: str = "", source: str = "", bank: str = "",
               min_amount: float | None = None, max_amount: float | None = None, q: str = "") -> list[dict[str, Any]]:
        needle = q.strip().lower()
        merchant = merchant.strip().lower()
        results = []
        for txn in self.transactions():
            if month and txn["month"] != month:
                continue
            if category and txn["category"] != category:
                continue
            if source and txn["source"] != source:
                continue
            if bank and txn["bank"] != bank:
                continue
            if merchant and merchant not in (txn.get("merchant") or "").lower():
                continue
            if min_amount is not None and txn["amount"] < min_amount:
                continue
            if max_amount is not None and txn["amount"] > max_amount:
                continue
            if needle:
                haystack = " ".join([txn.get("merchant", ""), txn["category"], txn["bank"],
                                     *(s["subject"] for s in txn["sources"]),
                                     *(s["sender"] for s in txn["sources"])]).lower()
                if needle not in haystack:
                    continue
            results.append(txn)
        return results

    def email_report(self, month: str) -> tuple[str, str, str]:
        """(subject, html, plain text) for the month-end email: totals by category and by bank."""
        data = self.summary(month)
        subject = f"SpendLens: {data['label']} spending {inr(data['total'])}"
        refunds = (f"<p style='color:#555'>Includes {inr(data['refunds'])} of refunds, already subtracted.</p>"
                   if data["refunds"] else "")
        body = f"""<div style="font-family:Segoe UI,Arial,sans-serif;color:#111;max-width:560px">
<h2 style="margin:0 0 4px">{data['label']} spending</h2>
<p style="margin:0 0 16px;font-size:20px"><strong>{inr(data['total'])}</strong> across {data['count']} payments</p>
{_html_table("Category", data["categories"], data["total"])}{refunds}
<h3 style="margin:24px 0 8px">By bank</h3>
{_html_table("Bank", data["banks"], data["total"])}
<p style="color:#888;font-size:12px">"{NO_BANK}" means the emails for that payment didn't say which bank paid.<br>
Sent by SpendLens on {datetime.now().strftime('%d %b %Y')}.</p></div>"""
        lines = [f"{data['label']} spending: {inr(data['total'])} ({data['count']} payments)", "", "By category"]
        lines += [f"  {c['name']:<20} {inr(c['amount']):>14}" for c in data["categories"]]
        if data["refunds"]:
            lines += [f"  Includes {inr(data['refunds'])} of refunds, already subtracted."]
        lines += ["", "By bank"]
        lines += [f"  {b['name']:<20} {inr(b['amount']):>14}" for b in data["banks"]]
        return subject, body, "\n".join(lines)


def _html_table(label: str, rows: list[dict[str, Any]], total: float) -> str:
    cell = "padding:6px 12px;border-bottom:1px solid #e5e5e5"
    head = "padding:6px 12px;border-bottom:2px solid #111"
    body = "".join(
        f"<tr><td style='{cell}'>{html.escape(r['name'])}</td>"
        f"<td style='{cell};text-align:right'>{r['count']}</td>"
        f"<td style='{cell};text-align:right'>{inr(r['amount'])}</td></tr>"
        for r in rows) or "<tr><td colspan='3' style='padding:12px'>No spending found this month.</td></tr>"
    return (f"<table style='border-collapse:collapse;width:100%;font-size:14px'>"
            f"<thead><tr><th style='{head};text-align:left'>{label}</th>"
            f"<th style='{head};text-align:right'>Payments</th><th style='{head};text-align:right'>Amount</th></tr></thead>"
            f"<tbody>{body}</tbody><tfoot><tr><td style='padding:8px 12px;font-weight:bold'>Total</td><td></td>"
            f"<td style='padding:8px 12px;text-align:right;font-weight:bold'>{inr(total)}</td></tr></tfoot></table>")
