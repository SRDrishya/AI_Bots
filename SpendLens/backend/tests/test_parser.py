import pytest

from app.parser import mask_sensitive, parse_email

HDFC = "HDFC Bank InstaAlerts <alerts@hdfcbank.net>"


@pytest.mark.parametrize("sender, subject, text, kind, amount, merchant, source", [
    (HDFC, "You have done a UPI txn. Check details!",
     "Dear Customer, Rs.250.00 has been debited from account **1234 to VPA swiggy.upi@axisbank SWIGGY "
     "on 12-11-26. Your UPI transaction reference number is 431234567890.",
     "debit", 250.0, "Swiggy", "bank"),
    ("ICICI Bank <credit_cards@icicibank.com>", "Transaction alert for your ICICI Bank Credit Card",
     "INR 1,499.00 spent using ICICI Bank Card XX9876 on 12-Nov-26 on AMAZON PAY INDIA. Avl Limit: INR 2,00,000.00.",
     "debit", 1499.0, "Amazon", "bank"),
    ("SBI Card <onlinesbicard@sbicard.com>", "Transaction Alert",
     "Rs.3,200.50 spent on your SBI Credit Card ending 4321 at INDIAN OIL PETROL PUMP on 10/11/26.",
     "debit", 3200.5, "Indian Oil Petrol Pump", "bank"),
    ("Google Pay <googlepay-noreply@google.com>", "You paid ₹120 to Chaayos",
     "You paid ₹120 to Chaayos. UPI transaction ID: 123456789012", "debit", 120.0, "Chaayos", "upi"),
    ("Swiggy <noreply@swiggy.in>", "Your Swiggy order summary",
     "Item Total ₹ 300 Delivery fee ₹ 30 Taxes ₹ 15 Grand Total ₹ 345", "debit", 345.0, "Swiggy", "merchant"),
    ("Netflix <info@account.netflix.com>", "Your Netflix receipt",
     "Thanks for your payment. Amount paid: ₹649.00 for Premium plan.", "debit", 649.0, "Netflix", "merchant"),
    ("Airtel <noreply@airtel.in>", "Payment received for your Airtel postpaid bill",
     "Amount paid: ₹499.00", "debit", 499.0, "Airtel", "merchant"),
    ("Amazon.in <payments-messages@amazon.in>", "Refund processed for your order",
     "We've processed your refund of Rs. 899.00 for the cancelled item.", "refund", 899.0, "Amazon", "merchant"),
])
def test_spend_emails(sender, subject, text, kind, amount, merchant, source):
    result = parse_email(sender, subject, text)
    assert result.status == "spend"
    assert (result.kind, result.amount, result.merchant, result.source) == (kind, amount, merchant, source)


@pytest.mark.parametrize("sender, subject, text, reason", [
    (HDFC, "Account credited", "Rs.85,000.00 has been credited to your account **1234 by NEFT SALARY.", "credit"),
    ("HDFC Bank <alerts@hdfcbank.net>", "Payment received on your credit card",
     "We have received payment of Rs.12,500.00 towards your HDFC Bank Credit Card XX1234.", "credit card bill payment"),
    (HDFC, "Rs 5,000 debited towards credit card",
     "Rs 5,000.00 has been debited from a/c **1234 towards your ICICI credit card bill.", "credit card bill payment"),
    (HDFC, "OTP for transaction", "Your OTP for transaction of Rs. 500 at Amazon is 123456.", "otp"),
    ("Amazon.in <shipment-tracking@amazon.in>", "Your order has been delivered", "Order Total: ₹1,299", "status update"),
    ("Axis Bank Alerts <alerts@axis.bank.in>", "Important information regarding your Debit Card",
     "We hope you are enjoying the benefits of your Debit Card no. XX1234. Personal accident insurance coverage "
     "of up to INR 5 Lakh. Joining & annual fee: the debit card annual fee will be revised to INR 650.",
     "amount unclear"),
    ("ICICI Bank <cards@icicibank.com>", "Your e-statement for November",
     "Total amount due Rs 24,000. Minimum due Rs 1,200.", "statement"),
    ("Friend <friend@example.com>", "Lunch plans", "See you at 1pm, my treat!", "no amount"),
])
def test_ignored_emails(sender, subject, text, reason):
    result = parse_email(sender, subject, text)
    assert result.status == ("unknown" if reason == "amount unclear" else "ignore")  # unknown -> AI decides
    assert result.reason == reason


def test_receipt_with_several_unlabelled_amounts_needs_ai():
    result = parse_email("Shop <orders@unknownshop.in>", "Your order",
                         "Your order: Shirt Rs 799, Socks Rs 199. Thank you!")
    assert result.status == "unknown"


def test_mask_hides_account_numbers_but_keeps_amounts():
    masked = mask_sensitive("Rs 1500000 debited from A/c XX123456, ref 431234567890, mail a.b@bank.com")
    assert "1500000" in masked
    assert "123456" not in masked and "431234567890" not in masked and "a.b@bank.com" not in masked


@pytest.mark.parametrize("sender, source, text, bank", [
    ("HDFC <alerts@hdfcbank.net>", "bank", "Rs 100 debited", "HDFC Bank"),
    ("SBI Card <onlinesbicard@sbicard.com>", "bank", "Rs 100 spent", "SBI"),  # SBI Card merged into SBI
    ("Google Pay <googlepay-noreply@google.com>", "upi",
     "You paid ₹120 to swiggy@icici from your Axis Bank account", "Axis Bank"),        # payee's VPA bank ignored
    ("Swiggy <noreply@swiggy.in>", "merchant",
     "Get 10% off with HDFC cards! Grand Total ₹345. Paid via ICICI Bank Credit Card", "ICICI Bank"),
    ("Swiggy <noreply@swiggy.in>", "merchant", "Get 10% off with HDFC cards! Grand Total ₹345", ""),  # ad only
    ("PhonePe <noreply@phonepe.com>", "upi", "Paid ₹50 from State Bank of India a/c", "SBI"),
])
def test_detect_bank(sender, source, text, bank):
    from app.parser import detect_bank
    assert detect_bank(sender, source, text) == bank


# New .bank.in sender domains and the alert wording ICICI / HDFC use (names and numbers changed).
@pytest.mark.parametrize("sender, subject, text, amount, merchant", [
    ("credit_cards@icici.bank.in", "Transaction alert for your ICICI Bank Credit Card",
     "Dear Customer,\nYour ICICI Bank Credit Card XX1234 has been used for a transaction of INR 521.00 on "
     "Nov 27, 2026 at 10:48:20. Info: UPI-123456789-CREDPAYS.\nThe Available Credit Limit on your card is "
     "INR 67,051.00.\nIn case you have not done this transaction, to report it please call on 18001080.",
     521.0, "Credpays"),
    ("credit_cards@icici.bank.in", "Transaction alert for your ICICI Bank Credit Card",
     "Your ICICI Bank Credit Card XX1234 has been used for a transaction of INR 21,189.00 on Nov 01, 2026 "
     "at 09:00:00. Info: AMAZONPAYINDIAPVTLTD.\nThe Available Credit Limit on your card is INR 50,000.00.",
     21189.0, "Amazon"),
    ("HDFC Bank InstaAlerts <alerts@hdfcbank.bank.in>", "You have done a UPI txn. Check details!",
     "Dear Customer,\nRs.50.00 is debited from your account ending 1234 towards VPA *****ab12@pty "
     "(Mr Ravi Kumar) on 08-11-26.\nWe're here to support you in every step of the way.",
     50.0, "Ravi Kumar"),
])
def test_new_bank_domains_and_formats(sender, subject, text, amount, merchant):
    from app.parser import detect_bank
    result = parse_email(sender, subject, text)
    assert (result.status, result.source, result.amount, result.merchant) == ("spend", "bank", amount, merchant)
    assert detect_bank(sender, "bank", text) in {"ICICI Bank", "HDFC Bank"}


def test_delivery_app_receipt_is_read_on_delivery():
    result = parse_email("noreply@instamart.in", "Your Instamart order was successfully delivered",
                         "Order Items 1 x Milk ₹30.00 Order Summary Item Bill ₹595.62 Handling Fee ₹12.00 "
                         "Grand Total ₹607.06")
    assert (result.status, result.amount, result.merchant) == ("spend", 607.06, "Instamart")
