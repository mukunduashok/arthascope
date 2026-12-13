# Design 07 — Merchants and categories

Status: **v1 — implemented**

## How a transaction gets its category (first match wins)

| # | Source (`category_source`) | Changed automatically later? |
|---|---|---|
| 1 | `user` — you set it (API) | Never |
| 2 | `import` — matched row in your financial-coach export | Never |
| 3 | `merchant` — the merchant's remembered category | Yes, if the merchant's category changes |
| 4 | `rule` — keyword / payment-method rules (`RULES` in `app/domain/categorize.py`) | Yes |
| 5 | none — left for you (or AI later) | — |

Runs after every Gmail sync (`categorize.refresh`), touching only rows with no / automatic category.

## Merchants

- Key: a readable UPI id (`vpa:…`); banks often mask it with `*`, then the cleaned payee name (`name:…`).
- A merchant can remember one category, but its transactions may each have their own (Amazon: groceries one
  day, a dress the next). When you set a transaction's category the dashboard asks which of the merchant's
  transactions it applies to (`scope`):

  | Scope | This transaction | Earlier ones | Later and new ones | Merchant remembers |
  |---|---|---|---|---|
  | `this` (default) | yes | no | no | nothing |
  | `past` | yes | yes | no | nothing |
  | `future` | yes | keep their category | yes | the category, from this transaction's date on (`merchant.category_from`) |
  | `all` | yes | yes | yes | the category, for every date |

  Transactions you set yourself (`user`, `import`) are never changed by `past`, `future` or `all`. Earlier ones
  changed by `past` become `user` choices so a refresh doesn't undo them; with `future`, earlier ones that had
  their category from the merchant become `user` choices so they keep it. A transaction with no merchant
  (a masked UPI id you haven't named) can only be changed alone.

## Learning from financial-coach

`POST /api/categories/import-fincoach` (CSV export): each export row is matched to one of our transactions
by date and amount, only when the match is unique. Matched rows take your category (`import`); each merchant
takes the category you used most for it and the display name you gave it. Unmatched rows are only counted
(importing them would duplicate Gmail-parsed transactions). Re-run it after a long backfill to learn more. Rows it can't place stay uncategorised and are reviewed on the
Transactions page (filter "Uncategorised only").

## API

- `GET /api/categories` (with transaction counts), `GET /api/transactions?uncategorised=true&since=…&q=…` (filters, search; design 10), `GET /api/transactions/summary` (totals for the same filters), `PUT /api/transactions/{id}/notes`, `PUT /api/transactions/{id}/excluded` `{excluded}` ("Not an expense" for a debit, "Not income" for a credit: sets `exclude_from_reports`, so the income and spending reports and the monthly trend leave it out, e.g. the purchase of a voucher whose spending is counted when it is used; it stays in lists and account and card totals, and the list totals count it with "transfers, investments and …" as not counted), `DELETE /api/transactions/{id}` (soft delete: sets `deleted_at`, so lists, reports and card spend leave it out and a sync or re-import never brings it back; investments matched to it are freed; 404 if already deleted)
- `PUT /api/transactions/{id}/category` `{category_id, scope}` — `scope` is `this` (default), `past`, `future`
  or `all`; returns `{other_transactions_updated}`
- `POST /api/categories/refresh` — re-runs merchant linking, rules and transfer detection over all history.
  After a Gmail sync only the new transactions are looked at (rows still without a category; transfer
  detection covers the last 90 days or the sync's lookback, whichever is longer).

## Next

- AI suggestions for what's left (one transaction per call, accepted only into `ai`, shown for review).
