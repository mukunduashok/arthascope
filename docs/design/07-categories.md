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
- A merchant remembers one category. When you set a transaction's category with `apply_to_merchant`
  (default), the merchant learns it and its other automatic transactions follow; your own choices don't.

## Learning from financial-coach

`POST /api/categories/import-fincoach` (CSV export): each export row is matched to one of our transactions
by date and amount, only when the match is unique. Matched rows take your category (`import`); each merchant
takes the category you used most for it and the display name you gave it. Unmatched rows are only counted
(importing them would duplicate Gmail-parsed transactions). Re-run it after a long backfill to learn more. Rows it can't place stay uncategorised and are reviewed on the
Transactions page (filter "Uncategorised only").

## API

- `GET /api/categories` (with transaction counts), `GET /api/transactions?uncategorised=true&since=…&q=…` (filters, search; design 10), `GET /api/transactions/summary` (totals for the same filters), `PUT /api/transactions/{id}/notes`
- `PUT /api/transactions/{id}/category` `{category_id, apply_to_merchant}`
- `POST /api/categories/refresh` — re-runs merchant linking, rules and transfer detection over all history.
  After a Gmail sync only the new transactions are looked at (rows still without a category; transfer
  detection covers the last 90 days or the sync's lookback, whichever is longer).

## Next

- AI suggestions for what's left (one transaction per call, accepted only into `ai`, shown for review).
