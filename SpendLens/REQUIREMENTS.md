# SpendLens: Requirements

Agreed with the user on 2026-11-30.

## Goal
Read the user's Gmail, find spending emails, and show how much was spent each month, broken
down by category, along with the list of individual spendings.

## Decisions

| Topic | Decision |
|---|---|
| Gmail access | Gmail API with OAuth (PKCE). Scopes are `gmail.readonly` and `gmail.send`. The refresh token is kept in the OS credential store (keyring). One Gmail account. |
| Sources counted | Bank debit and credit-card alerts, UPI alerts (GPay, PhonePe, Paytm and others), merchant receipts and invoices, subscriptions and bills |
| Extraction | Hybrid. Regex rules handle known formats. OpenAI is called only for emails the rules cannot parse. |
| AI privacy | Sends only the sender, subject and the first ~1,500 characters of plain text. Account, card, phone and reference numbers are masked. |
| Currency | INR only (₹ / Rs / INR) |
| Duplicates | Auto-dedupe: same direction and amount, within 3 hours, from a different channel (bank alert, UPI app or merchant receipt). Two alerts from the same channel must also name the same merchant, and two emails from the same sender are always separate purchases. Amount comes from the bank or UPI alert. Merchant and category come from the merchant email. |
| Categories | Editable default set: Food & Dining, Groceries, Shopping, Transport, Fuel, Bills & Utilities, Subscriptions, Rent, Health, Entertainment, Travel, Education, Transfers, Other. Each category has editable keywords. |
| Refunds | Subtracted from the month's spend, in the same category |
| Other credits | Not tracked (salary and other incoming money are ignored) |
| Self-transfers | Counted (category Transfers) |
| Credit card bill payments | Excluded, because the card swipes are already counted |
| Scan range | The user picks a date range in the UI |
| New mail | The backend polls Gmail every hour (`POLL_MINUTES`) while it is running |
| Storage | JSON files in `backend/data/` |
| Backend | Python FastAPI |
| Frontend | React (Vite, JavaScript) with Recharts |
| Dashboard | Monthly category breakdown and top merchants |
| Spending list | Filter by month, category, merchant, source and amount, plus text search. Each item links to its source email. |
| Month-end email | Sent by the running backend on the last day of the month (after `MONTH_END_HOUR` IST), through the Gmail API to the connected address, at most once per month. Contains a category totals table. |
| Missed month-end | Not sent automatically. The user picks a month in the UI and sends that report manually. |
