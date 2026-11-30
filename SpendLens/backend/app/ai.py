"""OpenAI fallback for emails the regex rules can't read. Only trimmed, masked text is sent."""
from __future__ import annotations

import json
import logging
from typing import Any

from app.parser import mask_sensitive, to_amount

log = logging.getLogger(__name__)

MAX_CHARS = 1500
SYSTEM_PROMPT = """You read one email from an Indian user's inbox and decide whether it records money the user SPENT.
Reply with JSON only:
{"is_spend": bool, "kind": "debit" | "refund" | "none", "amount": number, "merchant": string, "category": string}
Rules:
- "debit": the user paid / was charged (bank debit, card swipe, UPI payment, receipt, invoice, bill or subscription paid).
- "refund": money returned for an earlier purchase.
- "none" (is_spend=false): salary or other incoming money, credit card bill payments, OTPs, statements,
  payment reminders, offers/ads, shipping updates, failed or declined transactions.
- Only count money that HAS BEEN paid by this user. Notices that merely mention an amount are "none":
  fee or price changes, card benefits / insurance cover / limits, exam or event notices listing a fee,
  invoices addressed to someone else, newsletters, group mails.
- amount: the final INR amount actually paid (grand total), as a number without commas.
- merchant: short shop/service/payee name, "" if unknown.
- category: exactly one of the provided category names."""


class AIExtractor:
    def __init__(self, api_key: str, model: str, client: Any = None) -> None:
        self.model = model
        self.client = client
        if client is None and api_key:
            from openai import OpenAI  # imported lazily so the app runs without the package configured
            self.client = OpenAI(api_key=api_key, max_retries=2, timeout=30)

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def extract(self, sender: str, subject: str, text: str, categories: list[str]) -> dict[str, Any] | None:
        """Return {"kind", "amount", "merchant", "category"} for a spend, {} for not-a-spend,
        or None when the call failed (so the email can be retried later)."""
        if not self.client:
            return None
        email = mask_sensitive(f"From: {sender}\nSubject: {subject}\n\n{text[:MAX_CHARS]}")
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": f"Categories: {', '.join(categories)}\n\nEmail:\n{email}"},
                ],
            )
            data = json.loads(response.choices[0].message.content or "{}")
        except Exception as exc:  # network, quota, bad JSON: never break a sync over one email
            log.warning("AI extraction failed: %s", exc)
            return None
        kind = data.get("kind")
        amount = to_amount(str(data.get("amount", "")))
        if not data.get("is_spend") or kind not in {"debit", "refund"} or amount is None:
            return {}
        category = data.get("category") if data.get("category") in categories else ""
        return {"kind": kind, "amount": amount,
                "merchant": str(data.get("merchant") or "").strip()[:40], "category": category}
