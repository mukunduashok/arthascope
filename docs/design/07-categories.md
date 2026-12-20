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

## Suggestion pilot (offline, nothing shown or saved)

Before building suggestions for what's left, `app/domain/category_suggest.py` measures how well a text-match
baseline (no model) would do. Run it with `docker compose exec api python -m app.cli evaluate-categories`; it
only reads, and prints counts and category names, never merchants or amounts.

- **Examples:** merchants with human labels (`user`, `import`, `merchant`), each taking the majority category
  of those transactions (ties left out). `rule` rows are not examples: rules re-derive them.
- **Matching:** each merchant is a set of words from its key, display name and descriptions (IDF-weighted,
  cosine). The 5 most similar labelled merchants vote with their similarity, **one vote per merchant** however
  many transactions it has. No suggestion if the best match is below the threshold or the winning category has
  under 60% of the votes.
- **Evaluation:** each labelled merchant is held out in turn and predicted from the others (never a random
  split of its repeated payments). Precision = correct / suggested; coverage = suggested / labelled merchants.
  "Rows covered" is the share of today's uncategorised rows (not transfers, deleted or excluded) that would
  get a suggestion; those have no answer, so they give no precision.

First run (December 2026, 524 labelled merchants, 1,195 uncategorised rows):

| Min similarity | Coverage | Precision | Uncategorised rows covered |
|---|---|---|---|
| 0.2 | 35% | 75% | 28% |
| 0.4 | 22% | 80% | 16% |
| 0.6 | 16% | 87% | 12% |

Matching money in and money out separately was tried and dropped: precision fell 2–4 points at every
threshold (refunds labelled with the merchant's expense category are the examples for credits). Common
mistakes are neighbouring expense categories (Transportation ↔ Food & Dining) and income matched to a
merchant you pay.

**Decision pending:** at 0.6, about 1 in 8 suggestions would be wrong and 12% of the backlog covered. Next is
comparing local embeddings on the same evaluation; build the review UI only if one of them saves real work.

## Next

- A review UI for suggestions (separate from the ledger; accepting one uses `this` unless you choose
  `future` / `all`), if the pilot above justifies it.
