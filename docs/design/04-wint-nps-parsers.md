# Design 04 — Wint Wealth and NPS parsers

Status: **v1 — implemented**

## Wint Wealth emails (`app/parsers/wint.py`)

| Email (sender `transactions@` / `receipts@wintwealth.com`) | What we store |
|---|---|
| "Your order receipt for X is here" | Bond `instrument` (ISIN, name, coupon, face value, maturity, repayment terms) + `buy` transaction (units, clean price, total incl. accrued interest, charges, order id, YTM) |
| "Just Credited: Monthly Interest for X" | `coupon` (pre-TDS interest) + `tax` (TDS, negative) |
| "Just Credited: Amortised Principal and Interest for X" | `principal_repayment` + `coupon` + `tax` |
| "Asset Matured: Principal and Interest credited for X" | `maturity` + `coupon` + `tax` (maturity closes the holding in valuation) |
| Payment / investment confirmations, marketing | ignored (the receipt has everything) |

- Emails are read as label/value lines (`app/parsers/text.py`), so layout changes in HTML don't matter.
- Account: the receipt's DP + client ID (same account as the NSDL section of the CDSL CAS). Credit emails
  have no DP ID → the account already holding that ISIN, else the only Wint demat, else a "Wint Wealth"
  platform account.
- Dedupe: `wint:order:<order id>`, `wint:<kind>:<isin>:<payout date>`.
- Bond names: the CDSL CAS only gives ISINs; the first Wint email for a bond replaces that placeholder.

## NPS statements (`app/parsers/nps.py`)

KFintech CRA emails a cumulative transaction statement PDF (`kcra@kfintech.com`).

| Section | What we store |
|---|---|
| Header | `account` kind `nps`, identifier `<PRAN>-T1` / `-T2` |
| Investment Details | `holding_snapshot` per scheme (E/C/G/A) + NAV `price` |
| Transaction Details | `contribution` (cash out; `details.by = employer` for employer contributions), `charge` (CRA billing: units out, no cash), `switch_in/out` (rebalancing / scheme change), with units and NAV |

- Two kinds of statement: **whole history** (since PRAN opening) and **period** (the monthly emails, no
  opening balance printed). Checks: holdings must add up to the printed total; then either transaction units
  add up exactly to each scheme's holding (whole history), or every row has units x NAV = amount (period).
  Otherwise the email fails and nothing is stored. Verified against a whole-history statement (contributions
  equal the printed total) and monthly emails.
- Monthly emails are financial-year-to-date ("Apr 01 to <month>") and overlap; dedupe keys make that a no-op.
  Three transaction layouts, all generic CRA wording (v3):
  - **fund rows** (2025-26 on): one row per scheme; the scheme line may come before or after the numbers,
    so each "… PENSION FUND" line starts a block that must hold exactly one scheme and one amount row;
  - **columns** (2024-25): schemes side by side, with no "Transaction Details" heading (the table starts
    after the holdings total). A NAV's position under the `NAV` headers gives the scheme, so partial
    (rebalancing) rows map correctly. The printed opening units must reconcile: opening + transactions =
    holding, per scheme;
  - header fallbacks: tier from "SCHEME X - TIER I", date from "as of Nov 30, 2024", fund manager
    without "A/C".
  Verified on a year of monthly emails: opening units + all transactions = latest holdings, to 8 decimals.
- History before the oldest email needs one whole-history statement (`POST /api/imports/nps`).
- The statement has no PAN → `owner` is left empty (set it once in the UI later).
- Password: stored as a `nps` source password (same API as CAS).
