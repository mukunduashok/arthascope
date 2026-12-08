# Design 06 — Prices and net worth

Status: **v1 — implemented**

## Prices (`app/market/prices.py`), daily 21:30 IST + on worker start

| Source (free) | Covers | Notes |
|---|---|---|
| AMFI `NAVAll.txt` | Every mutual fund NAV, by ISIN | Also replaces raw statement names with AMFI's official scheme names |
| NSE bhavcopy (UDiFF CSV zip) | Stocks, ETFs, SGBs, REITs, InvITs, by ISIN | Looks back up to 7 days for holidays |
| Statements (CAS, NPS) | Price on the statement date | Already stored by the parsers |

Bonds and G-secs are **not** priced from NSE: they trade rarely and some quotes are per 100 of face value.
They are valued at book value instead (below). Each source fails independently; a failure is logged and
retried the next day.

## Valuation (`app/analytics/networth.py`)

All inputs (snapshots, transactions, prices, balances) are loaded once (`positions_for`), then any number of
dates are valued in memory; `positions(..., account_ids=…)` loads only the given accounts. A history rebuild
(`rebuild_history`) values all missing weeks from one load and stores them with one DELETE and chunked multi-row
INSERTs. The rules below are applied per date.

For each (account, instrument):
1. Units = latest statement snapshot on/before the date + units of transactions after it
   (no snapshot: transactions only, e.g. a bond bought after the last CAS). A holding no statement lists
   counts only trades after the account's latest statement (anything older would have been listed).
2. A `maturity` transaction after the snapshot closes the holding, and so does a `maturity_date` before the
   day (a statement keeps listing a bond for a while after it is redeemed).
3. Value = units × latest price on/before the date; else the snapshot value minus principal repaid
   since; else units × last transaction price.

Cash accounts (savings, current, wallet, cash) = latest balance snapshot on/before the date.
Credit cards and loans are not counted yet (their outstanding isn't in alerts; comes from statements).

The worker stores each day's positions in `valuation` → net worth history. Past weeks are backfilled: a
point every Monday since the first statement or balance, valued with what was known on that day (latest
statement, balance and price on or before it). Earlier fund transactions are not used as a start date: before
the first statement nothing else is known, so totals would only show data coverage growing.

Each holding also has a **type** (what it is, in everyday terms: bank accounts, prepaid cards & wallets,
mutual funds, stocks, ETFs, bonds, NPS, gold, deposits, provident funds…), from the instrument kind, else the
account kind. Asset class stays separate (what it is exposed to): an NPS equity scheme is type NPS, class
equity.

One account per demat (DP + client id) and per NPS PRAN, whatever a statement calls the depository
participant: CAS files named Wint's DP "FOURDEGREEWATER SERVICES" before "WINT SECURITIES", which had created
the demat twice and counted its bonds twice (merged by migration 0008).

## API

- `GET /api/networth?as_of=YYYY-MM-DD&owner_id=…` (`owner_id`: only that person's accounts; the UI sends the selected profile; it ignores the Overview's account choice, design 10) — total, by asset class / type / account kind (keyed by enum), by owner
  (a list; `owner_id` null for accounts nobody owns yet), every holding (with its type, `account_id` +
  `instrument_id` as its identity, and the date its value is based on, to spot stale values).
- `GET /api/networth/history?since=…&owner_id=…` — stored totals (weekly backfill + daily from the worker).
- `POST /api/networth/history/rebuild?full=…` — backfill missing Mondays; `full=true` also recomputes
  stored days (after fixing data, e.g. merging accounts). Returns 202 and runs in the background; read the
  result from `/history`. Writers of valuations (rebuild, the worker's daily run, imports) take a PostgreSQL
  advisory lock (`app/db/locks.py`), so they never overlap, whichever process runs them; 409 while a rebuild
  is running.

Imports (Groww files and uploaded statements) store today's valuation again after importing, in the same
transaction. Gmail sync does not; the worker's 21:30 run does.

## Known limits

- Credit card dues and loans (liabilities) are missing until card statements / loan data are parsed. The Cards page (design 10) shows what each billing cycle added to a card, which is not the card's balance.
- EPF, PPF, FD, gold, property: need manual entry (not built yet).
- Listed instruments (stocks, ETFs…) are priced from NSE only; AMFI prices mutual funds only. For each instrument and day the first price stored wins.
