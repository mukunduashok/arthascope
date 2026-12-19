# Design 10 — Nicknames, card billing cycles, overview choice, notes and search

Status: **implemented** (migration `0009`). The pages that show these are described in
[09 dashboard UI](09-dashboard-ui.md); the tables in [02 data model](02-data-model.md).

## Nicknames

- `account.nickname` (≤ 60 characters, null = none). `Account.display_name` is the nickname, else `name`.
  Lists and reports show `display_name` (transactions, overview cards, net worth holdings, card pages); the
  statement name stays in `name` and is shown under the nickname on the Data page.
- A bank account's debit cards live in `details.debit_cards` (last digits, learned from alerts or by merging a
  `card-1234` placeholder account). Their nicknames are in `details.debit_card_nicknames` (`{suffix: name}`).
- The Data page offers nicknames for savings, current, credit-card and wallet accounts (not folios or demats).
- Merging account A into B keeps B's nickname (else A's). A merged debit-card placeholder's nickname becomes
  that card's nickname on B.
- API: `PATCH /api/accounts/{id}` `{owner_id?, nickname?, statement_day?}` (only the fields sent change; null
  clears; a blank nickname is null), `PUT /api/accounts/{id}/debit-cards/{suffix}` `{nickname}`.

## Credit card billing cycles

- `details.statement_day` (1–31) on a credit card, set on the Cards or Data page. Only credit cards accept it.
- The cycle containing a day runs from the day after the previous statement day to the statement day
  inclusive. With day 15, 3 Dec 2026 is in 16 Nov – 15 Dec. A month shorter than the day ends on its last day
  (day 31: 1 Feb – 28 Feb). Code: `analytics/cards.py` (`cycle_bounds`, `cycles_of`; one query for all cards).
- Per cycle: `spent` (debits), `credits` (refunds or payments seen on the card), `outstanding = spent −
  credits`, `transactions`. Soft-deleted rows are excluded.
- **Limit:** bank alerts carry purchases and refunds, not statements, due dates or bill payments on the card
  side. So "outstanding" is what the cycle added to the bill, not the card's balance, and paying the bill does
  not reduce it. Card statements would fix this (see design 08, "Not yet").
- API: `GET /api/cards?owner_id=` (open cards with the current cycle, null until the day is set),
  `GET /api/cards/{id}/cycles?count=12` (1–36, current first; 422 without a statement day).

## Overview account choice

- Stored household-wide in `app_setting` under `overview_account_ids` (a sorted list of account ids). No row =
  show every open bank, credit card, wallet and cash account (the default). A saved list, even an empty one,
  shows only those accounts; accounts created later are not added.
- `GET /api/overview` applies the choice, then the profile's `owner_id`. Its totals (`total_balance`,
  `month_income`, `month_spending`, `savings_rate_pct`) add up the accounts shown only, counted like the
  spending summary (transfers between accounts and investments left out). `customised` and `hidden_accounts`
  tell the UI to say that some accounts are hidden.
- `GET` / `PUT /api/overview/accounts` `{account_ids: [..] | null}`; null forgets the choice; ids that are not
  open everyday accounts give 422.
- Net worth ignores the choice: it counts every account (and follows the profile picker).

## Transaction search, totals and notes

- `GET /api/transactions` and `GET /api/transactions/summary` share one filter: `uncategorised`, `category_id`,
  `account_id`, `owner_id`, `since`, `until`, `q`. The list adds `limit` / `offset`. Code: `analytics/transactions.py`
  (`Filter`, `search`, `summarise`); the router maps the result onto its response models.
- `q` is split on spaces; every word must match (AND). A word matches, case-insensitively and with `%` and `_`
  taken literally, any of: description, counterparty, UPI id, note, merchant name, category name; or, when it is
  a number ("1,500", "99.5"), the amount of either sign. No full-text index yet: fine at this size.
- Summary: `transactions`, `money_in` (credits), `money_out` (debits, positive), `net`, and `moved`: the part
  (both directions) that is a transfer or investment (linked to an own account, or category kind Transfer /
  Investment) or marked not counted (`exclude_from_reports`). Totals are over everything matching, not the page shown; with no filter that is all history.
  Spending and income proper are in `/api/spending/*`, which leave transfers out.
- `cash_transaction.notes` (≤ 1000 characters) is set by `PUT /api/transactions/{id}/notes` `{notes}` (blank or
  null removes it). Parsers never write it, so re-reading an email keeps it. Notes are searchable.
- **Renaming a merchant** (`PUT /api/transactions/{id}/merchant` `{name}`, the pencil beside a transaction's title): the
  title shown is the merchant's name, else the bank's description (e.g. `UPI to ******0000@ybl`, where the UPI id is masked
  and there is no merchant). The name is the merchant's, so every transaction of that merchant shows it. A transaction
  with no merchant gets one remembered by its description (`merchant_key = desc:<lower-cased, whitespace-collapsed
  description>`): the other unlinked transactions with the same description are named too, and so are future ones, because
  `link_merchants` attaches a nameless transaction to such a merchant (it never creates one for it). The original
  description stays under the title and is still searched. Blank names are refused; there is no "undo", rename again.

## Tests

`backend/tests/test_dashboard_api.py`: nicknames and merge, search (words, `%`, notes, amounts), summary totals,
notes, cycle bounds (incl. short months) and cycle totals, overview choice and its totals.
`backend/tests/test_jobs_and_api.py`: the `syncing` flag. Frontend: `features/transactions/model.test.ts`,
`features/cards/model.test.ts`.
