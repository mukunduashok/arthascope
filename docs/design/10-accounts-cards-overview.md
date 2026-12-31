# Design 10 — Nicknames, card billing cycles, overview choice, notes, search, tags and export

Status: **implemented** (migration `0009`; transaction times filled in by `0015`). The pages that show these are described in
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

- `GET /api/transactions`, `GET /api/transactions/summary` and `GET /api/transactions/export` share one
  filter: `uncategorised`, `category_id`, `account_id`, `owner_id`, `since`, `until`, `tag_id`, `untagged`, `q`.
  The list adds `limit` / `offset`. Code: `analytics/transactions.py` (`Filter`, `search`, `summarise`); the
  router maps the result onto its response models.
- `q` is split on spaces; every word must match (AND). A word matches, case-insensitively and with `%` and `_`
  taken literally, any of: description, counterparty, UPI id, note, merchant name, category name, the name of
  a tag on the transaction (`munnar` and `#munnar` both find `#trip-munnar`); or, when it is a number
  ("1,500", "99.5"), the amount of either sign. No full-text index yet: fine at this size.
- **Order and time.** Newest day first; within a day by `occurred_at`, newest first, rows without a time last,
  then by id. Each row carries `occurred_at` (null when unknown; where it comes from: design 05). The dashboard
  shows it as the time of day in India under the amount.
- **Default period.** The API has no default: no `since` / `until` means all history. The Transactions page
  opens on the last 30 days (today and the 29 days before it, India time: on 31 Dec that is 2 Dec to 31 Dec) and
  sends those dates. Its Period control (`features/transactions/model.ts`) offers Last 30 days, This month,
  Last month, This year, All time and Custom dates; the URL holds `period=` (absent = last 30 days), and
  `since` / `until` in the URL mean custom, so the links from Spending and Cards, which carry dates, open
  exactly their range. "Clear" returns to the last 30 days. The totals are of the period shown and say which.
- Summary: `transactions`, `money_in` (credits), `money_out` (debits, positive), `net`, and `moved`: the part
  (both directions) that is a transfer or investment (linked to an own account, or category kind Transfer /
  Investment) or marked not counted (`exclude_from_reports`). Totals are over everything matching, not the page shown; with no filter that is all history (the dashboard always sends a period unless you pick All time).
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

## Tags

- A transaction has one category and any number of tags (at most 10): your own labels such as `#online`,
  `#offline` or `#trip-munnar`. Tables `tag` and `cash_transaction_tag` (design 02); rules in `domain/tags.py`.
- **Names** are stored without the `#`: surrounding spaces and leading `#` are dropped and inner spaces become
  hyphens (`" #Trip Munnar "` → `Trip-Munnar`), at most 50 characters, blank refused (422). Names differing
  only in case are the same tag: creating or renaming to a name another tag has is refused (409), not merged.
  Changing only the case of a tag's own name is allowed. The check lower-cases both names in the database,
  exactly as the unique index on `lower(name)` compares them.
- `GET /api/tags?owner_id=` lists every tag by name with its transaction count (of that person's accounts when
  given; deleted transactions are not counted). `POST /api/tags` `{name}` adds one, `PATCH /api/tags/{id}`
  `{name}` renames it, `DELETE /api/tags/{id}` deletes it.
- **Renaming** changes the tag itself, so every transaction carrying it shows the new name. **Deleting** takes
  it off every transaction (`ON DELETE CASCADE` on the link); the transactions stay.
- `PUT /api/transactions/{id}/tags` `{tag_ids}` replaces the transaction's tags (an empty list removes them);
  an unknown id or more than 10 is 422. Parsers never write tags, so re-reading an email keeps them. A deleted
  transaction keeps its links but is not counted or listed.
- The list filters by one tag (`tag_id`) or by having none (`untagged`), and search matches tag names (above).
- Dashboard: tags show as chips under a transaction; "Add tags" / "Edit tags" in the row's ⋯ menu opens the
  picker (tick tags; a typed name picks the tag it names or makes a new one; Save). The Tag filter lists each
  tag with its count for the selected profile, and "Untagged only". The Data page's **Tags** tile lists all
  tags with counts (each opens its transactions, all time), and adds, renames (click the name) and deletes
  (the confirmation says how many transactions lose it).

## Export

- `GET /api/transactions/export?format=xlsx|pdf` plus the list's filters returns a file of **every** matching
  transaction (not one page), in the list's order. Code: `analytics/export.py` (`build`); the handler sets the
  content type and the file name (`arthascope-transactions-2026-12-02-to-2026-12-31.xlsx`, or `from-…`,
  `until-…`, `all`).
- Both files start with what they are limited to (period always; profile, account, category, tag and search
  words when set) and the totals of the summary (transactions, money in, money out, net), then one row per
  transaction: Date, Time (India, 24 h), Account (its display name), Description (the merchant's name, else
  the bank's description), Category, Tags, Method, Note, Amount (signed).
- **Excel** (openpyxl): dates and amounts are real date and number cells; every text cell is written as
  text, so a description from an email that starts with `=` is never run as a formula, and control characters
  a workbook cannot hold are dropped. The header row is frozen and has a filter.
- **PDF** (fpdf2, A4 landscape, page numbers): uses the built-in Helvetica font, which covers Latin-1 only,
  so no font file is shipped. Amounts are plain Indian-format numbers (`-1,50,000.50`) under "Amount (INR)",
  `••1234` prints as `**1234`, and a character outside Latin-1 (e.g. a note in Tamil) prints as `?`. The Excel
  file keeps every character.
- **Limits:** 2,000 rows for a PDF (100 to 130 pages, 4 to 6 seconds to lay out) and 50,000 for Excel (about
  10 seconds). More than that is refused (422, saying how many match) rather than cut short.
- Dashboard: the **Export** button beside the filters (an icon on a phone) offers Excel or PDF and downloads
  what the filters currently show, for the selected profile. The file holds real amounts whether or not
  amounts are hidden on screen.

## Tests

`backend/tests/test_dashboard_api.py`: nicknames and merge, search (words, `%`, notes, amounts), summary totals,
notes, cycle bounds (incl. short months) and cycle totals, overview choice and its totals; tag names and
duplicates, rename and delete reaching the transactions, counts, the tag filter and search; order by time;
both export files read back (openpyxl, pdfplumber), the row limit.
`backend/tests/test_bank_parser.py`, `test_amazon_pay.py`: the time of a transaction. `test_migrations.py`: the
backfill of times. `backend/tests/test_jobs_and_api.py`: the `syncing` flag.
Frontend: `features/transactions/model.test.ts` (periods, filters, tag names), `lib/dates.test.ts` (time of
day), `features/cards/model.test.ts`.
