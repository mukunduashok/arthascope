# Design 08 — Transfers, investment cash flows and the monthly summary

Status: **v1 — implemented**

Money moving between your own accounts, or into / out of investments, is real money but not spending or
income. `app/domain/transfers.py` finds it after categorisation, on every sync. Every rule links only when
the match is unambiguous; it may override `import`ed categories (financial-coach often filed card bill
payments as "Bills & Utilities", which double-counts card spends) but never your own (`user`) choices.
Found rows get `category_source = match`.

| # | Rule | Result |
|---|---|---|
| 1 | Bank debit/credit = net of one holding's transactions on a day (SIP + stamp duty, coupon − TDS), from 5 days before to 3 days after; nearest same-amount bank transaction wins when same-amount SIPs are days apart (ties skipped) | category Investment; `investment_transaction.cash_transaction_id` set |
| 2 | Alert names one of your accounts ("account ending xx2205"), suffix ≥ 3 digits, exactly one match | category Transfer; `counter_account_id` |
| 2a | Rule 2 also reads masked numbers in IMPS narrations ("IMPS-…-xxxxxxxxxx2202-…", "to account **2208") | as rule 2 |
| 3 | Card bill payment ("Credit Card Payment", CRED …) from a bank account | category Transfer; `counter_account_id` = the bank's card if it has exactly one |
| 4 | Debit in one of your accounts + credit of the same amount (≥ ₹100) in another, ≤ 2 days apart, no rival on either side | both Transfer, linked to each other |

Your data: 13 transfers, 10 investment cash flows (4 SIP NACH debits/month from SBI, 2 SIPs, coupons).

## Monthly summary — `GET /api/spending/summary?month=YYYY-MM`

- **Spending** = debits in expense categories or uncategorised; refunds reduce their category; card spends
  count when made (bill payments are transfers).
- **Income** = income categories + uncategorised credits.
- **Left out**, so each line means one thing:
  - `own_transfers`: between your household's accounts (linked to an own account). A move seen from both
    sides (debit here, credit there within 2 days) counts once.
  - `card_payments`: credit card bills (card spends already count when made).
  - `sent_to_others` / `received_from_others`: category Transfer but no own account on the other side
    (e.g. money to a relative, or UPI to friends imported as "Transfer" from financial-coach).
  - `invested_net`: investment cash flows (SIPs, bonds, NPS), minus what came back.
- Savings rate (`savings_rate_pct`) = (income − spending) / income as a percentage to one decimal; null without income.
  `owner_id` (optional) limits the summary to one person's accounts.
- Category lists carry `category_id` and a null name for uncategorised (the UI words it); `left_out` is an
  object with those five fixed keys.

## Last month against usual — `GET /api/spending/insight`

- The last completed month (India time) against the monthly average of the three months before it, counted
  with the same rows and buckets as the summary, so its total and categories match the Spending page.
- `baseline` is null until there is a reportable transaction dated before those three months; otherwise a
  partly synced first month would make the average look low. `categories` then carry `baseline` 0 and are
  ordered by amount; with a baseline, by rise (amount − baseline), biggest first. Averages are rounded to paise.
- Computed on request (one query plus an existence check), never stored, so corrections and backfills show at
  once. `owner_id` as for the summary.

## Regular payments — `/api/recurring`

Entered by you, not detected: automatic detection (grouping payees, amount bands, cadences) was tried and
dropped, as on real data it listed coincidences and missed real series whose bank narration changed. Stored in
`recurring_item` (`app/analytics/recurring.py` for the report, `app/api/recurring.py` for the endpoints):

- **An entry** is a name (yours, e.g. the fund behind a `NACH` debit), an optional category, an amount
  (< 0 payment, > 0 income), a frequency (weekly, monthly, quarterly, half-yearly, yearly) and one due date. It has no account or
  merchant: one month's payment can come from savings, the next from a card. So entries show in every profile.
- **Adding:** by hand on the Spending page, or from a transaction (its repeat button opens the same form,
  prefilled with the merchant's name, the category, the amount and the transaction's date). Change or rename an entry any
  time; remove it when it ends. Nothing is matched against transactions.
- **Due dates:** the stored date can be past or future; the next due date is the first one on or after today,
  counted from the stored date (31 Jan monthly → 28 Feb → 31 Mar, not drifting to the 28th). So a passed
  due date moves on by itself, and nothing claims a payment was missed.
- **Totals:** per month (a yearly ₹12,000 is ₹1,000 a month; weekly × 52 / 12), payments and income
  apart; and due in the next 30 days, counting a weekly entry each time it falls due.

`GET /api/recurring` lists entries by next due date with the totals; `POST /api/recurring`,
`PUT /api/recurring/{id}` and `DELETE /api/recurring/{id}` add, change and remove one.

## Not yet

- Card statements (to link each bill payment to the right card and get card dues for net worth).
- Per-person transfers: accounts have owners now, but moves between family members' accounts still count
  as household (`own_transfers`).
