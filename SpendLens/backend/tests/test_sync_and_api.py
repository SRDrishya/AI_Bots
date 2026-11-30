import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.ai import AIExtractor
from app.categories import Categories
from app.config import IST, Settings
from app.main import create_app
from app.reports import Reports, inr
from app.scheduler import Scheduler, is_month_end_due
from app.storage import Storage
from app.sync import SyncService

T0 = datetime(2026, 11, 12, 13, 0, tzinfo=IST)


def msg(mid, sender, subject, text, minutes=0):
    return {"id": mid, "sender": sender, "subject": subject, "text": text,
            "received_at": (T0 + timedelta(minutes=minutes)).astimezone(timezone.utc),
            "url": f"https://mail.google.com/#all/{mid}"}


SWIGGY_BANK = msg("m1", "HDFC <alerts@hdfcbank.net>", "UPI txn",
                  "Rs.345.00 has been debited from account **1234 to VPA bundl.swiggy@icici BUNDL TECHNOLOGIES on 12-11-26.")
SWIGGY_GPAY = msg("m2", "Google Pay <googlepay-noreply@google.com>", "You paid ₹345 to Swiggy",
                  "You paid ₹345 to Swiggy.", minutes=1)
SWIGGY_RECEIPT = msg("m3", "Swiggy <noreply@swiggy.in>", "Your Swiggy order summary",
                     "Item Total ₹ 330 Taxes ₹ 15 Grand Total ₹ 345", minutes=2)
TEA_1 = msg("m4", "HDFC <alerts@hdfcbank.net>", "UPI txn", "Rs.40.00 debited from account **1234 to VPA tea@ybl TEA STALL.", 60)
TEA_2 = msg("m5", "HDFC <alerts@hdfcbank.net>", "UPI txn", "Rs.40.00 debited from account **1234 to VPA tea@ybl TEA STALL.", 240)
SALARY = msg("m6", "HDFC <alerts@hdfcbank.net>", "Credit", "Rs.85,000.00 credited to your account by NEFT SALARY.", 5)
AMAZON_BUY = msg("m7", "Amazon.in <auto-confirm@amazon.in>", "Your Amazon.in order", "Order Total: ₹1,999.00", 10)
AMAZON_REFUND = msg("m8", "Amazon.in <payments-messages@amazon.in>", "Refund processed",
                    "We've processed your refund of Rs. 500.00.", 600)
ODD_SHOP = msg("m9", "Shop <orders@oddshop.in>", "Your order", "Shirt Rs 799, Socks Rs 199. Thank you!", 30)


class FakeGmail:
    def __init__(self, messages):
        self.messages = messages
        self.sent = []

    async def fetch_messages(self, start, end, skip_ids):
        return [m for m in self.messages if m["id"] not in skip_ids and start <= m["received_at"] < end]

    def status(self):
        return {"configured": True, "connected": True, "email": "me@example.com"}

    async def send_to_self(self, subject, html, text):
        self.sent.append((subject, html, text))
        return "me@example.com"


class FakeOpenAIClient:
    """Stands in for openai.OpenAI: always says 'debit ₹998 at Odd Shop, Shopping'."""
    def __init__(self):
        self.calls = 0
        outer = self

        class Completions:
            def create(self, **kwargs):
                outer.calls += 1
                content = ('{"is_spend": true, "kind": "debit", "amount": 998, "merchant": "Odd Shop", '
                           '"category": "Shopping"}')
                message = type("M", (), {"content": content})
                return type("R", (), {"choices": [type("C", (), {"message": message})]})

        self.chat = type("Chat", (), {"completions": Completions()})


def make_sync(tmp_path, messages, ai_client=None):
    storage = Storage(tmp_path)
    gmail = FakeGmail(messages)
    ai = AIExtractor("", "test-model", client=ai_client)
    return SyncService(storage, gmail, Categories(storage), ai), storage, gmail


def run_range(sync):
    return asyncio.run(sync.sync_range(T0 - timedelta(days=1), T0 + timedelta(days=1)))


def test_sync_dedupes_one_purchase_and_keeps_separate_ones(tmp_path):
    sync, storage, _ = make_sync(tmp_path, [SWIGGY_BANK, SWIGGY_GPAY, SWIGGY_RECEIPT, TEA_1, TEA_2, SALARY])
    stats = run_range(sync)
    txns = storage.load("transactions.json", [])
    swiggy = [t for t in txns if t["amount"] == 345.0]
    assert len(swiggy) == 1
    assert swiggy[0]["merchant"] == "Swiggy" and swiggy[0]["category"] == "Food & Dining"
    assert swiggy[0]["source"] == "bank" and len(swiggy[0]["sources"]) == 3
    assert swiggy[0]["bank"] == "HDFC Bank"                         # from the bank alert, not the receipt
    assert len([t for t in txns if t["amount"] == 40.0]) == 2      # two real teas from the same sender
    assert not any(t["amount"] == 85000.0 for t in txns)           # salary is not spending
    assert stats["merged"] == 2 and stats["ignored"] == 1


def test_refund_is_subtracted_in_same_category(tmp_path):
    sync, storage, _ = make_sync(tmp_path, [AMAZON_BUY, AMAZON_REFUND])
    run_range(sync)
    summary = Reports(storage).summary("2026-11")
    assert summary["total"] == 1499.0 and summary["refunds"] == 500.0
    assert summary["categories"] == [{"name": "Shopping", "amount": 1499.0, "count": 1}]


def test_unreadable_email_goes_to_ai_or_is_retried_later(tmp_path):
    sync, storage, _ = make_sync(tmp_path, [ODD_SHOP])
    assert run_range(sync)["unreadable"] == 1
    assert storage.load("transactions.json", []) == []
    assert "m9" not in sync.state()["processed_ids"]               # retried once AI is available

    fake = FakeOpenAIClient()
    sync.ai = AIExtractor("", "test-model", client=fake)
    assert run_range(sync)["read_by_ai"] == 1
    txn = storage.load("transactions.json", [])[0]
    assert (txn["amount"], txn["merchant"], txn["category"], txn["parsed_by"]) == (998.0, "Odd Shop", "Shopping", "ai")
    assert run_range(sync)["emails_checked"] == 0 and fake.calls == 1   # processed ids are skipped


def test_category_rename_moves_transactions(tmp_path):
    sync, storage, _ = make_sync(tmp_path, [SWIGGY_RECEIPT])
    run_range(sync)
    cats = Categories(storage)
    items = [dict(c, name="Eating out") if c["name"] == "Food & Dining" else c for c in cats.all()]
    cats.replace_all(items, {"Food & Dining": "Eating out"})
    assert storage.load("transactions.json", [])[0]["category"] == "Eating out"


def test_month_end_email_sent_once(tmp_path):
    sync, storage, gmail = make_sync(tmp_path, [SWIGGY_RECEIPT])
    run_range(sync)
    scheduler = Scheduler(sync, gmail, Reports(storage), poll_minutes=60, month_end_hour=21)
    assert not is_month_end_due(datetime(2026, 11, 30, 20, 59, tzinfo=IST), 21)
    assert is_month_end_due(datetime(2026, 11, 30, 21, 0, tzinfo=IST), 21)
    assert not is_month_end_due(datetime(2026, 11, 29, 23, 0, tzinfo=IST), 21)

    month_end = datetime(2026, 11, 30, 21, 30, tzinfo=IST)
    asyncio.run(scheduler.tick(month_end))
    asyncio.run(scheduler.tick(month_end + timedelta(minutes=5)))
    assert len(gmail.sent) == 1
    subject, html, _ = gmail.sent[0]
    assert "November 2026" in subject and "Food &amp; Dining" in html and "₹345" in html
    assert "By bank" in html and "Not identified" in html          # the receipt alone names no bank


def test_spending_by_bank_including_old_records(tmp_path):
    sync, storage, _ = make_sync(tmp_path, [SWIGGY_BANK, SWIGGY_RECEIPT, AMAZON_BUY])
    run_range(sync)
    txns = storage.load("transactions.json", [])
    for txn in txns:
        txn.pop("bank", None)                                       # as saved before banks were tracked
    storage.save("transactions.json", txns)
    reports = Reports(storage)
    assert reports.summary("2026-11")["banks"] == [
        {"name": "HDFC Bank", "amount": 345.0, "count": 1},
        {"name": "Not identified", "amount": 1999.0, "count": 1},
    ]
    assert [t["amount"] for t in reports.search(bank="HDFC Bank")] == [345.0]
    assert reports.banks() == ["HDFC Bank", "Not identified"]


def test_old_sbi_card_records_show_as_sbi(tmp_path):
    storage = Storage(tmp_path)
    storage.save("transactions.json", [{"id": "t1", "date": "2026-11-02T10:00:00+05:30", "month": "2026-11",
                                        "kind": "debit", "amount": 500.0, "merchant": "Fuel", "category": "Fuel",
                                        "source": "bank", "bank": "SBI Card", "sources": []}])
    assert Reports(storage).summary("2026-11")["banks"] == [{"name": "SBI", "amount": 500.0, "count": 1}]


def test_receipt_merges_with_card_alert_despite_small_difference(tmp_path):
    alert = msg("c1", "credit_cards@icici.bank.in", "Transaction alert for your ICICI Bank Credit Card",
                "Your ICICI Bank Credit Card XX1234 has been used for a transaction of INR 606.00 on Nov 12, 2026. "
                "Info: UPI-1234-SWIGGY.")
    receipt = msg("c2", "noreply@instamart.in", "Your Instamart order was successfully delivered",
                  "Item Bill ₹595.62 Handling Fee ₹12.00 Grand Total ₹607.06", minutes=20)
    other = msg("c3", "noreply@instamart.in", "Your Instamart order was successfully delivered",
                "Grand Total ₹448.00", minutes=40)                  # paid some other way: stays on its own
    sync, storage, _ = make_sync(tmp_path, [alert, receipt, other])
    run_range(sync)
    txns = sorted(storage.load("transactions.json", []), key=lambda t: t["amount"])
    assert [(t["amount"], t["merchant"], t["category"], t["bank"]) for t in txns] == [
        (448.0, "Instamart", "Groceries", ""),
        (606.0, "Instamart", "Groceries", "ICICI Bank"),           # charged amount, receipt's details
    ]


def test_rescan_replaces_spendings_in_range(tmp_path):
    sync, storage, gmail = make_sync(tmp_path, [SWIGGY_RECEIPT, TEA_1])
    run_range(sync)
    gmail.messages = [TEA_1]                                         # rules now say the receipt isn't spending
    assert asyncio.run(sync.sync_range(T0 - timedelta(days=1), T0 + timedelta(days=1)))["emails_checked"] == 0
    asyncio.run(sync.sync_range(T0 - timedelta(days=1), T0 + timedelta(days=1), rescan=True))
    assert [t["amount"] for t in storage.load("transactions.json", [])] == [40.0]
    assert len(sync.state()["processed_ids"]) == 2                   # no duplicate ids


def test_inr_uses_indian_grouping():
    assert inr(1234567.5) == "₹12,34,567.50"
    assert inr(999) == "₹999"


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path, google_client_id="", google_client_secret="",
                        redirect_base="http://127.0.0.1:8000", frontend_url="http://localhost:5173",
                        openai_api_key="", openai_model="x", poll_minutes=60, month_end_hour=21,
                        host="127.0.0.1", port=8000)
    gmail = FakeGmail([SWIGGY_BANK, SWIGGY_RECEIPT, TEA_1, AMAZON_BUY])
    app = create_app(settings, gmail=gmail, ai=AIExtractor("", "x"), start_scheduler=False)
    with TestClient(app) as test_client:
        test_client.gmail = gmail
        yield test_client


def test_api_flow(client):
    stats = client.post("/api/sync", json={"start": "2026-11-12", "end": "2026-11-12"}).json()
    assert stats["added"] == 3 and stats["merged"] == 1
    assert client.get("/api/months").json() == {"months": ["2026-11"]}

    summary = client.get("/api/summary", params={"month": "2026-11"}).json()
    assert summary["total"] == 2384.0
    assert summary["top_merchants"][0]["name"] == "Amazon"

    food = client.get("/api/transactions", params={"category": "Food & Dining"}).json()
    assert food["net_total"] == 345.0
    assert food["transactions"][0]["sources"][0]["url"].startswith("https://mail.google.com")
    assert len(client.get("/api/transactions", params={"q": "tea"}).json()["transactions"]) == 1
    assert len(client.get("/api/transactions", params={"min_amount": 1000}).json()["transactions"]) == 1
    assert client.get("/api/banks").json() == {"banks": ["HDFC Bank", "Not identified"]}
    hdfc = client.get("/api/transactions", params={"bank": "HDFC Bank"}).json()
    assert hdfc["net_total"] == 385.0 and all(t["bank"] == "HDFC Bank" for t in hdfc["transactions"])

    assert client.post("/api/reports/2026-11/email").json() == {"sent_to": "me@example.com"}
    assert client.get("/api/status").json()["sent_months"] == ["2026-11"]
    assert client.get("/api/summary", params={"month": "2026-13"}).status_code == 400
    assert client.post("/api/sync", json={"start": "2026-11-12", "end": "2026-11-01"}).status_code == 400
