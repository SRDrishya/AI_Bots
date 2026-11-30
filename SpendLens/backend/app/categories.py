"""Spending categories: an editable list of names, each with keywords used to auto-categorize."""
from __future__ import annotations

import re
from typing import Any

from app.storage import CATEGORIES, TRANSACTIONS, Storage

OTHER = "Other"

DEFAULT_CATEGORIES: list[dict[str, Any]] = [
    {"name": "Food & Dining", "keywords": [
        "swiggy", "zomato", "eatsure", "dominos", "domino's", "pizza hut", "mcdonald", "kfc", "burger king",
        "starbucks", "cafe", "restaurant", "dineout", "eatclub", "box8", "faasos", "behrouz", "chaayos"]},
    {"name": "Groceries", "keywords": [
        "bigbasket", "blinkit", "zepto", "instamart", "jiomart", "dmart", "grofers", "more retail",
        "reliance fresh", "spencer", "nature's basket", "supermarket", "grocery", "milkbasket", "country delight"]},
    {"name": "Shopping", "keywords": [
        "amazon", "flipkart", "myntra", "ajio", "meesho", "nykaa", "tata cliq", "croma", "reliance digital",
        "decathlon", "ikea", "lifestyle", "westside", "pantaloons", "h&m", "zara", "uniqlo", "snapdeal"]},
    {"name": "Transport", "keywords": [
        "uber", "ola", "rapido", "namma yatri", "metro", "cmrl", "bmrcl", "dmrc", "fastag", "parking", "redbus"]},
    {"name": "Fuel", "keywords": [
        "petrol", "diesel", "fuel", "indian oil", "iocl", "hpcl", "bpcl", "bharat petroleum", "hp petrol", "shell"]},
    {"name": "Bills & Utilities", "keywords": [
        "electricity", "tneb", "tangedco", "bescom", "water bill", "gas bill", "indane", "bharat gas", "hp gas",
        "broadband", "act fibernet", "airtel", "jio", "vodafone", "vi postpaid", "bsnl", "recharge", "dth",
        "tata play", "insurance premium", "lic"]},
    {"name": "Subscriptions", "keywords": [
        "netflix", "spotify", "prime video", "amazon prime", "hotstar", "jiocinema", "youtube premium",
        "apple.com/bill", "icloud", "google one", "google play", "chatgpt", "openai", "microsoft 365",
        "adobe", "zee5", "sonyliv", "subscription"]},
    {"name": "Rent", "keywords": ["rent", "nobroker", "housing.com", "landlord", "maintenance charges"]},
    {"name": "Health", "keywords": [
        "pharmacy", "apollo", "medplus", "netmeds", "pharmeasy", "1mg", "tata 1mg", "practo", "hospital",
        "clinic", "diagnostic", "lab test", "cult.fit", "cultfit", "gym"]},
    {"name": "Entertainment", "keywords": [
        "bookmyshow", "pvr", "inox", "paytm insider", "steam", "playstation", "gaming", "movie"]},
    {"name": "Travel", "keywords": [
        "irctc", "makemytrip", "goibibo", "cleartrip", "yatra", "ixigo", "indigo", "air india", "akasa",
        "spicejet", "vistara", "oyo", "airbnb", "booking.com", "agoda", "hotel"]},
    {"name": "Education", "keywords": [
        "udemy", "coursera", "byju", "unacademy", "upgrad", "school fee", "college fee", "tuition", "course"]},
    {"name": "Transfers", "keywords": ["neft", "imps", "rtgs", "fund transfer", "self transfer"]},
    {"name": OTHER, "keywords": []},
]


class CategoryError(ValueError):
    """A safe, user-facing category error."""


def _keyword_pattern(keyword: str) -> re.Pattern[str]:
    # Word boundaries only where the keyword starts/ends with a word character ("h&m", "1mg" still match).
    start = r"(?<!\w)" if keyword[:1].isalnum() else ""
    end = r"(?!\w)" if keyword[-1:].isalnum() else ""
    return re.compile(start + re.escape(keyword) + end, re.I)


class Categories:
    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def all(self) -> list[dict[str, Any]]:
        saved = self.storage.load(CATEGORIES, None)
        if not saved:
            saved = [dict(item, keywords=list(item["keywords"])) for item in DEFAULT_CATEGORIES]
            self.storage.save(CATEGORIES, saved)
        if not any(item["name"] == OTHER for item in saved):
            saved.append({"name": OTHER, "keywords": []})
        return saved

    def names(self) -> list[str]:
        return [item["name"] for item in self.all()]

    def categorize(self, merchant: str, text: str = "") -> str:
        """Merchant name wins over the email text; within each, the first listed category wins."""
        categories = self.all()
        for haystack in (merchant, text):
            if not haystack:
                continue
            for item in categories:
                if any(_keyword_pattern(k).search(haystack) for k in item["keywords"] if k.strip()):
                    return item["name"]
        # Card descriptors run words together ("BIGBASKETINNOVATIVE"): look for longer keywords inside them.
        squeezed = re.sub(r"[^a-z0-9]", "", merchant.lower())
        if squeezed:
            for item in categories:
                for keyword in item["keywords"]:
                    key = re.sub(r"[^a-z0-9]", "", keyword.lower())
                    if len(key) >= 5 and key in squeezed:
                        return item["name"]
        return OTHER

    def replace_all(self, items: list[dict[str, Any]], renames: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """Save the edited list. `renames` maps old name -> new name so transactions follow along;
        transactions whose category was removed move to Other."""
        cleaned: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in items:
            name = str(item.get("name", "")).strip()[:40]
            if not name:
                raise CategoryError("Every category needs a name")
            if name.lower() in seen:
                raise CategoryError(f"Duplicate category: {name}")
            seen.add(name.lower())
            keywords = sorted({str(k).strip().lower() for k in item.get("keywords", []) if str(k).strip()})
            cleaned.append({"name": name, "keywords": keywords})
        if OTHER.lower() not in seen:
            cleaned.append({"name": OTHER, "keywords": []})
        self.storage.save(CATEGORIES, cleaned)

        valid = {item["name"] for item in cleaned}
        renames = renames or {}
        transactions = self.storage.load(TRANSACTIONS, [])
        changed = False
        for txn in transactions:
            new_name = renames.get(txn.get("category"), txn.get("category"))
            if new_name not in valid:
                new_name = OTHER
            if new_name != txn.get("category"):
                txn["category"] = new_name
                changed = True
        if changed:
            self.storage.save(TRANSACTIONS, transactions)
        return cleaned
