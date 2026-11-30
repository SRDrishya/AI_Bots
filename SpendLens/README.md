# SpendLens

SpendLens reads your Gmail and shows how much you spent each month, broken down by category, along
with every spending in a searchable list. Bank debit and credit-card alerts, UPI messages
(GPay, PhonePe, Paytm and others), merchant receipts, bills and subscriptions are all counted.
Amounts are in INR.

- **Dashboard:** a month picker, the month's total spend (after refunds), spend by category as a chart and a table, and the top merchants
- **Spendings:** filter by month, category, merchant, source and amount, plus text search. Each item links to its original Gmail message.
- **Settings:** connect Gmail, scan any date range, edit categories and their keywords
- **Automatic:** checks Gmail for new spending emails every hour, and emails you the month's category totals on the last day of the month

See [REQUIREMENTS.md](REQUIREMENTS.md) for every rule that was agreed: duplicates, refunds, card bills and privacy.

## How it reads emails

1. Gmail is searched for likely money emails, skipping the Promotions and Social tabs.
2. Built-in rules read known formats: bank and UPI alerts, and receipts with a "Grand Total" or "Amount paid" line.
   They skip OTPs, statements, salary credits, credit card bill payments and shipping updates.
3. Emails the rules can't read go to OpenAI, but only if `OPENAI_API_KEY` is set. Only the sender, the subject and
   the first ~1,500 characters are sent, with account, card, phone and reference numbers masked.
   Without a key these emails are skipped, and they are retried on the next scan.
4. One purchase often arrives as a bank alert, a UPI alert and a receipt. These are merged into a single spending:
   the amount comes from the bank alert, and the merchant and category come from the receipt.
5. Refunds are subtracted from the category of the original purchase.

## Setup

You need Python 3.11+ and Node.js 20+.

### 1. Set up Google sign-in (one time)

1. Go to <https://console.cloud.google.com/>, create a project, and enable the **Gmail API**.
2. **APIs & Services → OAuth consent screen**: choose *External*, fill in the app name and your email, and
   add yourself under **Test users**.
3. **Credentials → Create credentials → OAuth client ID**, application type **Web application**.
   Add the authorized redirect URI `http://127.0.0.1:8001/api/oauth/google/callback`.
4. Copy the client ID and secret into `backend/.env` (next step).

SpendLens asks for `gmail.readonly` (to read mail) and `gmail.send` (to email you the monthly report).
The sign-in token is stored in the Windows Credential Manager, not in a file.

### 2. Backend

```powershell
cd SpendLens\backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # then fill in GOOGLE_OAUTH_* and, optionally, OPENAI_API_KEY
python -m app               # runs on http://127.0.0.1:8001
```

### 3. Frontend

**During development** (live reload on http://localhost:5173):

```powershell
cd SpendLens\frontend
npm install
npm run dev
```

**For everyday use**, build the UI once. The backend then serves it on http://127.0.0.1:8001:

```powershell
cd SpendLens\frontend
npm install
npm run build
```

### 4. First run

1. Open the app, go to **Settings → Connect Gmail**, and approve access.
2. Under **Scan emails**, pick a date range (for example, the last 6 months) and click **Scan**.
3. Check the **Dashboard**. If a merchant lands in the wrong category, add it as a keyword to the
   right category in **Settings → Categories**.

## Settings (`backend/.env`)

| Variable | Default | Meaning |
|---|---|---|
| `GOOGLE_OAUTH_CLIENT_ID` / `GOOGLE_OAUTH_CLIENT_SECRET` | none | Required. From Google Cloud Console. |
| `OAUTH_REDIRECT_BASE` | `http://127.0.0.1:8001` | Must match the redirect URI registered with Google |
| `FRONTEND_URL` | automatic | Where to return after sign-in: the Vite dev server, or `/` once the UI is built |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | none / `gpt-4.1-mini` | Optional AI fallback for unusual email formats |
| `POLL_MINUTES` | `60` | How often to check Gmail for new spending emails while the backend runs |
| `MONTH_END_HOUR` | `21` | Hour (IST) on the last day of the month after which the report email is sent |

## Month-end email

On the last day of each month after `MONTH_END_HOUR`, the running backend syncs and then emails the
month's category totals to your connected Gmail address. It sends at most once per month.
The backend must be running at that time. If it wasn't, open the **Dashboard**, pick the month, and click
**Email this month's report**.

## Data

Everything is stored locally as JSON in `backend/data/`:

- `transactions.json`: your spendings
- `categories.json`: your categories and keywords
- `state.json`: which emails have been read, and which month reports were sent
- `account.json`: the connected Gmail address

Delete the folder to start over. **Disconnect** in Settings removes the Gmail sign-in but keeps your data.

## Tests

```powershell
cd SpendLens\backend
.venv\Scripts\python -m pytest
```
