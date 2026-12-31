# Design 05 — Bank and card alerts

Status: **v1 — implemented (parser version 11)**

## Approach: rules first, review the rest

The earlier prototype (financial-coach) sent 20 emails per LLM call and matched answers by position, so one skipped email shifted
every result after it. Here:

1. **One template per alert layout** (`TEMPLATES` in `app/parsers/bank.py`): a regex over the email's text
   lines, with named groups (amount, account, date, counterparty, VPA, reference, balance). No AI.
2. **The amount always comes from the email text** (regex), so it can't be invented.
3. **Looks like a transaction but no template matches** → `failed` with `UnknownTemplateError`. The Data
   page lists failed emails (`GET /api/gmail/emails`) with a link to open each in Gmail (content is never
   stored), "Dismiss" (not a transaction → `ignored`) and "Retry all" (`POST /api/gmail/emails/retry`).
   Bumping the parser `VERSION` re-reads them on the next sync.
   Adding a template and bumping `VERSION` re-parses those (and `ignored`) emails automatically.
4. **Not a transaction** (statements, offers, applications, declined) → `ignored`.
5. **Balance-only alerts** (HDFC "available balance … as of …") → `balance_snapshot` only.

AI fallback (later, AI phase): only for `UnknownTemplateError` emails, one email per call, strict JSON,
result accepted only if the amount appears in the email; your corrections go to `parse_correction`.

## Templates

| Template | Example (values changed) |
|---|---|
| `hdfc_upi` | Rs.250.50 is debited from your account ending 4321 towards VPA … (NAME) on 19-11-26 … reference no.: 6345… |
| `hdfc_upi_credit` | Rs.1500.00 has been successfully credited to your HDFC Bank account ending in 4321 … Sender: … (VPA: …) |
| `hdfc_card` | Rs. 1499.00 has been debited from your HDFC Bank Credit Card ending 7788 towards SHOP on 18 Oct, 2026 at … |
| `hdfc_prepaid_spend` / `_load` | You've spent Rs.INR 120 on HDFC Bank Prepaid Expense Solution card … / INR 2200 loaded on … |
| `hdfc_account` | Rs.25000.00 has been debited from HDFC Bank Account Number XX…4321 towards … with UMRN … on 13-Nov-2026 |
| `hdfc_transfer` | INR 25,000.00 has been debited from your account ending …4321 on 05-11-26 and credited to … via IMPS |
| `hdfc_deposit` | Amount received: INR … Account: XX4321 Date: 30-OCT-2026 Reference Details: … Available Balance: … |
| `hdfc_account_credit` | Your account XX4321 is credited with INR 3,000.00 on 30/10/26 at … via Cash Deposit Machine |
| `hdfc_netbanking_debit` | Rs. 25,000.00 has been debited from your Account number XX4321 for Credit Card Payment … (date = email date) |
| `hdfc_debit_card_atm` | … Debit Card ending 1111 for ATM withdrawal for Rs 2000.00 in … on 01-11-2026 … |
| `sbi_account` / `sbi_account_transfer` | Your A/C XXXXX123456 has credit for … of Rs … on 07/10/26. Avl Bal … / … Debited INR … -Transferred to … |
| `sbi_neft_credit` | Your account has been credited for NEFT received … Credited to Your A/c: XX3456 Amount: INR … UTR No.: … Date: 07/11/2026 Sent by: … Sender Bank IFSC: … |
| `sbi_neft_debit` | The details of the NEFT transaction originated by you … A/c Debited: XX3456 Date: 15/10/2026 UTR No.: … Beneficiary Name: … Amount Remitted: INR … |
| `sbi_yono_transfer` | Thank you for using YONO SBI for Fund Transfer … Transaction Status Successful Amount Rs.… Transaction Number … Date of Transaction 20.11.26 Debit account x3456 Beneficiary Name … |
| `sbi_card` | Rs.45.00 spent on your (Add-on) SBI Credit Card ending 9988 at … on 12-11-26 via UPI (Ref No. …) |
| `sbi_account_closure` | Your A/C X…1234 Credited. INR … on 07/10/26 on account of … - SBI |
| `sbi_card_reversal` | Rs.45.00 has been credited to your credit card ending with 9988 as reversal of UPI trxn dated 12-11-26 at … (UPI Ref No …) |
| `cub_account` | Savings No XXXXXXXX12 debited with INR 2000.00 towards … on 01-OCT-2026.Avl Bal … |
| `icici_account` | Your ICICI Bank Account XX123 has been credited with INR 512 on 30-Sep-26. Info: … |

State Bank of India sends transactions from several addresses of one domain, so the source lists
`*@alerts.sbi.bank.in` (migration 0016 replaced the single address in the default list): account alerts from
`cbsalerts.sbi@`, NEFT credits and debits from `neftinfo.itps@`, YONO transfers from `yonobysbi@`. The NEFT and
YONO emails are a table of labels and values; the page text is joined into one line, so a template reads them
as `Label: value Label: value …`. Holds, limit changes, KYC notices and e-statements from the same domain
state no transaction and are ignored.

## Amazon Pay balance (`parsers/amazon_pay.py`, source `amazon_pay`)

Mails from `no-reply@amazonpay.in` about the Amazon Pay balance (Shopping Voucher, Gift Card, Wallet), which no
bank alert covers. One wallet account **Amazon Pay Balance** per mailbox (owner = the mailbox's owner).

| Mail | Recorded as |
|---|---|
| "₹X was paid on Amazon.in" (Thanks for using Amazon Vouchers / Amazon Pay Balance) | debit, date = order date, reference = order id |
| "₹X added to your Amazon Pay Wallet" | credit, date = order date (the bank debit that funded it pairs with it as a transfer, design 08) |
| "Received Amount … ₹X" (refund voucher / gift card, cashback, monthly reward points), older "Cashback added to Amount …" | credit, date = day received, reference = reference or gift card id |

"Updated Amazon Pay Balance ₹X", when the mail has it, becomes a `balance_snapshot` (so the balance is as of
that mail, not live). Bill payments, recharges, ticket mails, declined payments and marketing are not read.
A mail with "Paid on Amount", "was Approved", "Received Amount", "You have added" or "successfully initiated"
whose layout is not known fails with `UnknownTemplateError` for review, like the bank templates.

Payments to merchants through Amazon Pay ("Your payment of ₹X to SWIGGY was successful", reference = the
Amazon Pay transaction id) and their refunds ("Your refund of ₹X for … is successfully initiated", the eligible
refund amount) are read too, on the same account, but **the mail does not say what paid for it**. When it was UPI
or a card, the bank sends its own alert and the same money is listed twice. The two cannot be matched reliably
(no shared reference, only a similar amount, date and merchant name), so both are kept and you delete or mark
one **Not an expense** on the Transactions page. Reading both is chosen over guessing: a missing transaction is
worse than one you can delete.

Buying a voucher shows up as a bank debit. Mark it **Not an expense** on the Transactions page (design 07) and
the spending is counted when the voucher is used, not twice. Refunds and cashback are credits and count as
income unless marked **Not income**. A new source starts with the initial lookback; run a backfill on the Data
page to read older mails.

## Storage

- `cash_transaction` per alert: signed amount, date, time (below), counterparty, VPA, method
  (UPI / card / NEFT / IMPS / NACH / ATM / cash / netbanking), reference, balance after, the matched
  sentence (`raw_description`).
- Account = bank + kind (savings / credit card / wallet) + last 4 digits. Debit-card alerts carry the card
  number, not the account: they go to the savings account listing the card in `details.debit_cards`, else
  the bank's only savings account, else the only one of that bank whose alerts arrive in the same mailbox
  (and the card is remembered in `details.debit_cards`), else a `card-<last4>` account. A `card-<last4>`
  account can be merged into the right one from the Data page (`POST /api/accounts/{account_id}/merge-into/{target_id}`).
- Owner: a new account gets the owner of the mailbox its alert arrived in (`gmail_account.owner_id`, set on
  the Data page; setting it also fills accounts seen only in that mailbox).
- Dedupe: `ref:<bank reference>` when the alert has one (also matches future statement imports), else
  `gmail:<account>:<message id>`. Some references are reused: a monthly NACH mandate's UMRN is the same every
  month, and a reversal carries the UPI reference of the original debit. When a row with that reference but another
  date or amount is already stored, the new one is a different transaction and gets the key
  `ref:<reference>:<date>:<amount>` (otherwise it would be dropped silently, as the monthly loan EMIs were).
  Migration 0012 puts the emails that were `parsed` but stored nothing back to `pending`, so the first sync after
  an upgrade reads them again and the lost transactions appear.
- An alert without a reference that reached **two mailboxes** (SBI Card emails both the card holder and the
  add-on holder, each copy with its own message id) is stored once: it is skipped when another mailbox's email
  received within 5 minutes already produced the same account, date, amount and counterparty. A transaction you
  deleted counts, so the other copy does not bring it back.
- SBI can announce one transfer in **two emails**, about a minute apart: YONO's, which has a
  reference, and the account alert ("Debited INR … -Transferred to …"), which has none. Not every transfer gets
  both, so both are read and the second is not stored: an SBI alert is skipped when a transaction of the same
  account, date and amount is stored with a time within 5 minutes of this email's arrival and is of the other
  kind (with a reference when this one has none, and the reverse). Two equal transfers made within minutes are
  both kept, from whichever kind was read first. The balance in the account alert is recorded either way. An
  alert without a time (below: it arrived after its day, or is a NEFT desk email) is always stored, and a
  deleted transaction counts.
- HDFC announces the same NACH debit twice: "… is deducted from your account … and added to ACH D- …" (not
  read: it has no reference to match the second alert with, so reading both would record the debit twice) and
  "… has been debited … towards … with UMRN …" (`hdfc_account`, which records it).
- **Time** (`occurred_at`): the time written in the alert when it has one (7 of the 32 templates: HDFC credit,
  debit and prepaid card, ATM and cash-deposit alerts). Otherwise the moment the email arrived (`parsers/base.py`
  `arrival_time`; alerts are sent within moments of the transaction), but only when that was on the
  transaction's day in India: an alert for the 19th that arrives at 00:15 on the 20th gets no time, because
  00:15 would be wrong. SBI's NEFT desk emails get no time at all (`sent_late` on the template): they go out
  hours after the transfer, some of them the next day, so their arrival says nothing about it. Amazon Pay
  emails state no time and follow the same rule as the alerts. Migration 0015 filled the
  transactions already stored from `processed_email.received_at`, without reading any email again; uploaded
  files have no arrival time. The time is for display and for ordering a day's rows; the only other reader is
  the SBI two-emails rule above.
- Balances in alerts → `balance_snapshot` (used for net worth).

## Done elsewhere

Categories ([07](07-categories.md)), transfers between your own accounts ([08](08-transfers.md)) and the
financial-coach CSV import are separate steps that run after parsing.

## Later (AI phase): local-AI fallback

Templates are per bank wording, never per user: no account numbers, names or amounts are hard-coded.
When a bank changes its wording (e.g. HDFC's 2025 "added to your account" credits, parser v8), an email
that looks like a transaction but matches no template should not be silently skipped:

1. Templates first (fast, exact).
2. No match → local model (Ollama) extracts amount, direction, date, account last 4, counterparty.
3. Accept only if checks pass: the amount appears in the email, the date is sensible, the balance adds up.
   Otherwise → "needs review".
4. Repeated new layouts → suggest a new generic template.
