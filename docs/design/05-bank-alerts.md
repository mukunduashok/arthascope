# Design 05 — Bank and card alerts

Status: **v1 — implemented (parser version 9)**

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
| `sbi_card` | Rs.45.00 spent on your (Add-on) SBI Credit Card ending 9988 at … on 12-11-26 via UPI (Ref No. …) |
| `sbi_account_closure` | Your A/C X…1234 Credited. INR … on 07/10/26 on account of … - SBI |
| `sbi_card_reversal` | Rs.45.00 has been credited to your credit card ending with 9988 as reversal of UPI trxn dated 12-11-26 at … (UPI Ref No …) |
| `cub_account` | Savings No XXXXXXXX12 debited with INR 2000.00 towards … on 01-OCT-2026.Avl Bal … |
| `icici_account` | Your ICICI Bank Account XX123 has been credited with INR 512 on 30-Sep-26. Info: … |

## Storage

- `cash_transaction` per alert: signed amount, date (+ time if given), counterparty, VPA, method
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
  `gmail:<account>:<message id>`.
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
