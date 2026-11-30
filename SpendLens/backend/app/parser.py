"""Rule-based extraction of INR spending from bank, UPI and merchant emails.

`parse_email` returns one of three outcomes:
  - status "spend":   a debit or refund with an amount (and usually a merchant)
  - status "ignore":  clearly not spending (salary credit, card bill payment, OTP, shipping update...)
  - status "unknown": looks money-related but the rules can't read it; the caller may ask the AI
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from email.utils import parseaddr

# Sender domain -> bank name shown in the UI.
BANK_NAMES = {
    "hdfcbank.net": "HDFC Bank", "hdfcbank.com": "HDFC Bank", "icicibank.com": "ICICI Bank",
    "sbi.co.in": "SBI", "sbicard.com": "SBI", "axisbank.com": "Axis Bank", "axis.bank.in": "Axis Bank",
    "kotak.com": "Kotak", "kotak.bank.in": "Kotak", "yesbank.in": "Yes Bank", "indusind.com": "IndusInd Bank",
    "idfcfirstbank.com": "IDFC FIRST Bank", "federalbank.co.in": "Federal Bank", "pnb.co.in": "PNB",
    "bankofbaroda.com": "Bank of Baroda", "bankofbaroda.co.in": "Bank of Baroda", "canarabank.com": "Canara Bank",
    "unionbankofindia.co.in": "Union Bank", "aubank.in": "AU Bank", "rblbank.com": "RBL Bank",
    "sc.com": "Standard Chartered", "citi.com": "Citi", "hsbc.co.in": "HSBC", "americanexpress.com": "American Express",
    "aexp.com": "American Express", "getonecard.app": "OneCard", "iob.in": "Indian Overseas Bank",
    "indianbank.in": "Indian Bank", "bankofindia.co.in": "Bank of India", "dbs.com": "DBS", "jupiter.money": "Jupiter",
    "fi.money": "Fi", "equitasbank.com": "Equitas", "bandhanbank.com": "Bandhan Bank", "kvb.co.in": "Karur Vysya Bank",
    "cityunionbank.com": "City Union Bank",
}
BANK_DOMAINS = tuple(BANK_NAMES)
# Bank names as they appear inside UPI alerts and receipts ("Paid via HDFC Bank Credit Card").
# More specific names come first ("State Bank of India" before "Bank of India").
BANK_TEXT = [(re.compile(r"\b(?:" + pattern + r")\b", re.I), name) for pattern, name in [
    ("hdfc", "HDFC Bank"), ("icici", "ICICI Bank"), ("sbi|state bank of india", "SBI"),
    ("axis", "Axis Bank"), ("kotak", "Kotak"), ("yes bank", "Yes Bank"),
    ("indusind", "IndusInd Bank"), ("idfc", "IDFC FIRST Bank"), ("federal bank", "Federal Bank"),
    ("pnb|punjab national bank", "PNB"), ("bank of baroda", "Bank of Baroda"),
    ("canara", "Canara Bank"), ("union bank", "Union Bank"), ("au (?:small finance )?bank", "AU Bank"),
    ("rbl", "RBL Bank"), ("standard chartered", "Standard Chartered"), ("citi(?:bank)?", "Citi"),
    ("hsbc", "HSBC"), ("american express|amex", "American Express"), ("onecard", "OneCard"),
    ("indian overseas bank", "Indian Overseas Bank"), ("indian bank", "Indian Bank"),
    ("bank of india", "Bank of India"), ("dbs", "DBS"), ("bandhan", "Bandhan Bank"),
    ("karur vysya|kvb", "Karur Vysya Bank"), ("city union bank", "City Union Bank"),
]]
PAYMENT_METHOD_RE = re.compile(
    r"(?:paid (?:via|using|with|from|by)|payment (?:method|mode)|pay(?:ment)? via|debited from|charged to|"
    r"card used|from your)[:\s]+(.{0,60})", re.I | re.S)
VPA_RE = re.compile(r"\S+@\S+")
UPI_DOMAINS = ("phonepe.com", "paytm.com", "mobikwik.com", "bhimupi.org.in", "npci.org.in", "amazonpay.in")
MERCHANT_DOMAINS = {
    "swiggy.in": "Swiggy", "swiggy.com": "Swiggy", "zomato.com": "Zomato", "amazon.in": "Amazon",
    "amazon.com": "Amazon", "flipkart.com": "Flipkart", "myntra.com": "Myntra", "ajio.com": "AJIO",
    "meesho.com": "Meesho", "nykaa.com": "Nykaa", "uber.com": "Uber", "olacabs.com": "Ola",
    "rapido.bike": "Rapido", "bigbasket.com": "BigBasket", "blinkit.com": "Blinkit", "zeptonow.com": "Zepto",
    "instamart.in": "Instamart", "jiomart.com": "JioMart", "netflix.com": "Netflix", "spotify.com": "Spotify", "hotstar.com": "Disney+ Hotstar",
    "youtube.com": "YouTube", "apple.com": "Apple", "bookmyshow.com": "BookMyShow", "irctc.co.in": "IRCTC",
    "makemytrip.com": "MakeMyTrip", "goibibo.com": "Goibibo", "cleartrip.com": "Cleartrip", "goindigo.in": "IndiGo",
    "airindia.com": "Air India", "airtel.in": "Airtel", "airtel.com": "Airtel", "jio.com": "Jio",
    "pharmeasy.in": "PharmEasy", "1mg.com": "Tata 1mg", "apollo247.com": "Apollo 247", "netmeds.com": "Netmeds",
    "dominos.co.in": "Domino's", "redbus.in": "redBus", "urbancompany.com": "Urban Company", "openai.com": "OpenAI",
    "udemy.com": "Udemy", "coursera.org": "Coursera", "decathlon.in": "Decathlon", "croma.com": "Croma",
}
# Delivery apps send their only receipt when the order arrives, so "delivered" is not a mere status update.
RECEIPT_ON_DELIVERY = {"Swiggy", "Instamart", "Zomato", "Blinkit", "Zepto", "BigBasket", "JioMart", "Domino's"}
# Indian banks are moving to <name>.bank.in sender domains (e.g. alerts@hdfcbank.bank.in).
BANK_IN_LABELS = {
    "hdfcbank": "HDFC Bank", "hdfc": "HDFC Bank", "icici": "ICICI Bank", "icicibank": "ICICI Bank",
    "sbi": "SBI", "sbicard": "SBI", "axis": "Axis Bank", "axisbank": "Axis Bank", "kotak": "Kotak",
    "yesbank": "Yes Bank", "yes": "Yes Bank", "indusind": "IndusInd Bank", "idfcfirst": "IDFC FIRST Bank",
    "idfcfirstbank": "IDFC FIRST Bank", "federal": "Federal Bank", "federalbank": "Federal Bank", "pnb": "PNB",
    "bankofbaroda": "Bank of Baroda", "bob": "Bank of Baroda", "canarabank": "Canara Bank", "canara": "Canara Bank",
    "unionbank": "Union Bank", "unionbankofindia": "Union Bank", "aubank": "AU Bank", "au": "AU Bank",
    "rbl": "RBL Bank", "rblbank": "RBL Bank", "iob": "Indian Overseas Bank", "indianbank": "Indian Bank",
    "bankofindia": "Bank of India", "boi": "Bank of India", "bandhan": "Bandhan Bank", "bandhanbank": "Bandhan Bank",
    "kvb": "Karur Vysya Bank", "cityunionbank": "City Union Bank", "cub": "City Union Bank", "equitas": "Equitas",
}

AMOUNT = r"(?:₹|\brs\.?|\binr)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
AMOUNT_RE = re.compile(AMOUNT, re.I)
TOTAL_LABELS = (
    "grand total", "order total", "total amount paid", "amount paid", "total paid", "total amount",
    "bill amount", "net amount", "total payable", "amount charged", "amount payable", "total",
)
TOTAL_RES = [re.compile(re.escape(label) + r"\s*(?:\([^)]*\))?\s*[:\-]?\s*" + AMOUNT, re.I) for label in TOTAL_LABELS]

OTP_RE = re.compile(r"\b(?:otp|one[- ]time password|verification code)\b", re.I)
STATEMENT_RE = re.compile(r"\b(?:e-?statement|statement (?:for|of)|minimum (?:amount )?due|payment due|due date reminder)\b", re.I)
STATUS_RE = re.compile(
    r"\b(?:shipped|dispatched|out for delivery|delivered|arriving|rate your|how was your|feedback|"
    r"cancell?ed|cancellation|return (?:request|pickup)|track your)\b", re.I)
CC_PAYMENT_RE = re.compile(
    r"(?:payment\b.{0,60}?\breceived\b.{0,40}?\bcredit card|credit card (?:bill|payment)|card bill|"
    r"towards (?:your )?(?:\w+ )?credit card|paid your (?:\w+ )?credit card|credit card dues)", re.I | re.S)
REFUND_RE = re.compile(r"\b(?:refund(?:ed)?|reversal|reversed|chargeback)\b", re.I)
DEBIT_RE = re.compile(
    r"\b(?:debited|spent|paid|payment of|purchase|charged|withdrawn|transaction of|debit|sent|"
    r"order (?:placed|confirmed|summary)|receipt|invoice|your order|thank you for (?:your )?(?:order|payment|purchase)|"
    r"bill paid|renewed|subscription)\b", re.I)
CREDIT_RE = re.compile(r"\b(?:credited|received|deposited|you got)\b", re.I)
# In a bank alert the amount must sit next to one of these; "Debit Card" or "INR 650 fee from 10-12" don't count.
TXN_VERB_RE = re.compile(
    r"\b(?:debited|spent|used for (?:a )?transaction|transaction of|paid|sent|withdrawn|charged|deducted|"
    r"purchase of|transferred)\b", re.I)
TXN_VERB_DISTANCE = 120
LAKH_AFTER_RE = re.compile(r"^\s*(?:lakh|lac|crore|cr)\b", re.I)

MERCHANT_PATTERNS = [
    # HDFC: "towards VPA *****k1ii@pty (Mr Ravuthar Nainamo)" - the name in brackets is the payee.
    re.compile(r"\bVPA\s+\S+\s*\(([^)]{2,40})\)", re.I),
    re.compile(r"\bUPI[/-](?:P2[AM][/-])?(?:\d+[/-])?([A-Za-z][A-Za-z0-9 .&'_-]{1,40}?)(?=[/-]|\.?\s|\.?$)", re.I),
    # ICICI: "Info: AMAZON PAY INDIA." (UPI payments are caught by the pattern above)
    re.compile(r"\bInfo:?\s+([A-Za-z][\w .&'*-]{1,40}?)(?=\.?\s*$|\.\s)", re.I | re.M),
    re.compile(r"\b(?:paid to|sent to|payment to|to vpa|towards vpa|vpa)\s+([\w.\-]+@[\w.]+)", re.I),
    re.compile(r"\bat\s+([A-Za-z0-9][\w .&'*/-]{1,40}?)(?=\s+on\b|\s+via\b|\s+using\b|\s+ref\b|\s+txn\b|\s+for\b|\s*[.,;(]|\s*$)", re.I),
    # ICICI style: "spent using Card XX9876 on 12-Nov-26 on AMAZON PAY INDIA." (merchant in capitals)
    re.compile(r"\bon\s+([A-Z][A-Z0-9 .&'*/-]{2,40}?)(?=\s*\.(?:\s|$)|\s*,|\s+[Aa]vl\b|\s*$)"),
    re.compile(r"\b(?:paid to|sent to|payment to|to)\s+([A-Za-z][\w .&'-]{1,40}?)(?=\s+on\b|\s+via\b|\s+using\b|\s+ref\b|\s+upi\b|\s+from\b|\s*[.,;(]|\s*$)", re.I),
]
MERCHANT_STOPWORDS = re.compile(
    r"^(?:your|you|a/?c|account|the|bank|mobile|card|beneficiary|registered|us|this|ref|info|report|call|"
    r"support|help|know|check|view|block|sms|contact|reach|write|avoid|be|keep)\b", re.I)
HONORIFIC_RE = re.compile(r"^(?:mr|mrs|ms|miss|dr|shri|smt)\.?\s+", re.I)


@dataclass
class ParseResult:
    status: str                    # "spend" | "ignore" | "unknown"
    kind: str = ""                 # "debit" | "refund"
    amount: float = 0.0
    merchant: str = ""
    source: str = "other"          # "bank" | "upi" | "merchant" | "other"
    reason: str = ""
    notes: list[str] = field(default_factory=list)


def to_amount(raw: str) -> float | None:
    try:
        value = float(raw.replace(",", ""))
    except ValueError:
        return None
    return round(value, 2) if 0 < value < 10_000_000 else None


def sender_domain(sender: str) -> str:
    address = parseaddr(sender)[1].lower()
    return address.rsplit("@", 1)[-1] if "@" in address else ""


def _matches(domain: str, known: str) -> bool:
    return domain == known or domain.endswith("." + known)


def bank_from_sender(sender: str) -> str:
    domain = sender_domain(sender)
    known = next((name for d, name in BANK_NAMES.items() if _matches(domain, d)), "")
    if known or not domain.endswith(".bank.in"):
        return known
    # New-style bank domain: alerts@hdfcbank.bank.in, credit_cards@icici.bank.in ...
    label = domain[: -len(".bank.in")].rsplit(".", 1)[-1]
    return BANK_IN_LABELS.get(label) or _bank_in_text(parseaddr(sender)[0]) or f"{label.upper()} Bank"


def _bank_in_text(text: str) -> str:
    text = VPA_RE.sub(" ", text)  # "to swiggy@icici" names the shop's bank, not yours
    return next((name for pattern, name in BANK_TEXT if pattern.search(text)), "")


def detect_bank(sender: str, source: str, text: str) -> str:
    """Which of the user's banks/cards paid. "" when the email doesn't say."""
    if source == "bank":
        return bank_from_sender(sender)
    if source == "upi":
        found = _bank_in_text(text[:800])
        if found:
            return found
    # Receipts mention banks in offers too, so only trust a bank named right after "paid via" etc.
    for match in PAYMENT_METHOD_RE.finditer(text[:3000]):
        found = _bank_in_text(match.group(1))
        if found:
            return found
    return ""


def classify_source(sender: str) -> tuple[str, str]:
    """Return (source kind, merchant name if the sender itself is a known merchant)."""
    name, address = parseaddr(sender)
    domain = sender_domain(sender)
    if address.lower().startswith("googlepay") or "google pay" in name.lower():
        return "upi", ""
    if domain.endswith(".bank.in") or any(_matches(domain, d) for d in BANK_DOMAINS):
        return "bank", ""
    if any(_matches(domain, d) for d in UPI_DOMAINS):
        return "upi", ""
    for known, label in MERCHANT_DOMAINS.items():
        if _matches(domain, known):
            return "merchant", label
    return "other", ""


def clean_merchant(raw: str) -> str:
    value = raw.strip(" .-_/*")
    if "@" in value:  # UPI VPA like swiggy.upi@axisbank -> Swiggy
        value = re.split(r"[@.]", value)[0]
        value = re.sub(r"\d{4,}", "", value)
    value = HONORIFIC_RE.sub("", re.sub(r"\s+", " ", value).strip(" .-_/*"))
    if not value or MERCHANT_STOPWORDS.match(value) or value.replace(" ", "").isdigit():
        return ""
    if value.isupper() or value.islower():
        value = value.title()
    return value[:40]


def compact(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


_BRANDS = sorted({label for label in MERCHANT_DOMAINS.values() if len(compact(label)) >= 5},
                 key=lambda label: -len(compact(label)))


def brand_name(merchant: str) -> str:
    """Card descriptors run words together ("AMAZONPAYINDIAPVTLTD"); show the brand ("Amazon") when one is inside."""
    squeezed = compact(merchant)
    return next((label for label in _BRANDS if compact(label) in squeezed), merchant)


def extract_merchant(text: str) -> str:
    for pattern in MERCHANT_PATTERNS:
        for match in pattern.finditer(text):
            merchant = clean_merchant(match.group(1))
            if merchant:
                return brand_name(merchant)
    return ""


def _first_position(pattern: re.Pattern[str], text: str) -> int:
    match = pattern.search(text)
    return match.start() if match else -1


def _labeled_total(text: str) -> float | None:
    for pattern in TOTAL_RES:
        found = [to_amount(m.group(1)) for m in pattern.finditer(text)]
        found = [value for value in found if value]
        if found:
            return found[-1]  # the final "total" line is the one after discounts and fees
    return None


def _transaction_amount(head: str) -> float | None:
    """First amount in a bank/UPI alert that sits next to a transaction verb ("Rs.50 is debited",
    "used for a transaction of INR 521"). Card-benefit and fee-change notices have none."""
    verbs = [m.start() for m in TXN_VERB_RE.finditer(head)]
    for match in AMOUNT_RE.finditer(head):
        if LAKH_AFTER_RE.match(head[match.end():]):
            continue  # "cover of INR 5 Lakh" is never a payment
        if any(abs(match.start() - at) <= TXN_VERB_DISTANCE for at in verbs):
            return to_amount(match.group(1))
    return None


def parse_email(sender: str, subject: str, text: str) -> ParseResult:
    source, known_merchant = classify_source(sender)
    head = f"{subject}\n{text[:800]}"

    if OTP_RE.search(subject) or OTP_RE.search(text[:200]):
        return ParseResult("ignore", source=source, reason="otp")
    if STATEMENT_RE.search(subject):
        return ParseResult("ignore", source=source, reason="statement")
    if (source == "merchant" and STATUS_RE.search(subject) and not REFUND_RE.search(subject)
            and not (known_merchant in RECEIPT_ON_DELIVERY and re.search(r"\bdelivered\b", subject, re.I))):
        return ParseResult("ignore", source=source, reason="status update")
    if not AMOUNT_RE.search(head) and not AMOUNT_RE.search(text):
        return ParseResult("ignore", source=source, reason="no amount")

    if REFUND_RE.search(head):
        kind = "refund"
    elif CC_PAYMENT_RE.search(head):
        return ParseResult("ignore", source=source, reason="credit card bill payment")
    else:
        debit_at = _first_position(DEBIT_RE, head)
        # A merchant only ever gives money back as a refund, so its "payment received" means you paid.
        credit_at = -1 if source == "merchant" else _first_position(CREDIT_RE, head)
        if debit_at < 0 and credit_at < 0:
            # A merchant email with an "Order Total"-style line is a receipt even without "paid".
            if not (source == "merchant" and (_labeled_total(text) or _labeled_total(subject))):
                return ParseResult("unknown", source=source, reason="no debit/credit wording")
            debit_at = 0
        if debit_at < 0 or (0 <= credit_at < debit_at):
            return ParseResult("ignore", source=source, reason="credit")
        kind = "debit"

    if source in {"bank", "upi"}:
        amount = _transaction_amount(head) if kind == "debit" else None
        if kind == "refund":
            match = AMOUNT_RE.search(head)
            amount = to_amount(match.group(1)) if match else None
    else:
        amount = _labeled_total(text) or _labeled_total(subject)
        if amount is None:
            distinct = {to_amount(m.group(1)) for m in AMOUNT_RE.finditer(head)} - {None}
            amount = distinct.pop() if len(distinct) == 1 else None
    if amount is None:
        return ParseResult("unknown", kind=kind, source=source, reason="amount unclear")

    merchant = known_merchant or extract_merchant(head)
    return ParseResult("spend", kind=kind, amount=amount, merchant=merchant, source=source)


_CURRENCY_BEFORE = re.compile(r"(?:₹|rs\.?|inr)\s*$", re.I)


def mask_sensitive(text: str) -> str:
    """Hide account/card/phone/reference numbers before text leaves the machine. Amounts are kept."""
    text = re.sub(r"[xX*]{2,}[\s-]?\d{2,}", "XXXX", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[email]", text)

    def hide(match: re.Match[str]) -> str:
        before = text[max(0, match.start() - 6):match.start()]
        return match.group(0) if _CURRENCY_BEFORE.search(before) else "#" * 4

    return re.sub(r"\d{6,}", hide, text)
