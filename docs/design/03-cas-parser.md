# Design 03 — CAS parser

Status: **v2 — review answers applied; implemented**
Scope: turn CAS PDFs (CAMS/KFintech mutual funds, CDSL/NSDL demat) into accounts, instruments,
transactions and holdings. Uses the open-source `casparser` library locally (no upload anywhere).
Out of scope: NPS statements (own design), NAV/price fetching, valuation and XIRR (analytics design),
manual file upload (implemented in `api/imports.py` / `ingest/file_import.py`; it reuses the same parse function).

## 1. Which senders send what

| Source | Sender | What it really is |
|---|---|---|
| `cams_cas` | `donotreply@camsonline.com` | CAMS detailed CAS (requested by the investor) ✅ |
| `cams_cas` | `KCRA@kfintech.com` | ⚠️ **NPS statements** (KFintech CRA), not MF CAS |
| `cdsl_cas` | `eCAS@cdslstatement.com` | CDSL monthly CAS ✅ (attachment typed `text/plain`!) |

Rules that follow:
- `nps` source: sender `kcra@kfintech.com`, enabled (its parser comes with the NPS design).
- `cams_cas`: add `-from:kcra@kfintech.com` to its extra query.
- `cams_cas` (migration 0007): also `subject:"Consolidated Account Statement"`. Fund-house SIP / purchase /
  redemption confirmations have their own passwords and add nothing the CAS lacks; CDSL CAS gives holdings
  only, the CAMS CAS gives MF transactions (cost, XIRR, capital gains).
- NPS emails once recorded under `cams_cas` were re-routed by migration 0004 (its unparsed `pending`
  `processed_email` rows and its sync state were removed; the next sync picks them up under `nps`). Migration 0007
  also removed the `needs_password` rows of fund-house confirmations.
- Find PDFs by `.pdf` name or `%PDF` header, never by MIME type.

## 2. Passwords (change: several per source)

CDSL/NSDL PDFs use the **PAN of the account holder**; family members have different PANs. CAMS uses the
password chosen when requesting it.

- `pdf_password` becomes `(id, source, label, password_enc)`, unique `(source, label)` — e.g.
  `cdsl_cas / "Me"`, `cdsl_cas / "Spouse"`. Migration `0004` (small; table has no data yet).
- The parser tries each password of the source. All fail → `needs_password` (as designed in 01).

## 3. Flow

```
email ─► PDF attachments ─► casparser.read_cas_pdf(BytesIO(pdf), password)   # in memory, in a limited child process (design 01, 6a)
        │                     ├─ IncorrectPasswordError → try next password → none left: needs_password
        │                     ├─ "Could not identify the CAS issuer" → not a CAS (e.g. other CAMS PDF): ignored
        │                     └─ other casparser error → failed (error code stored)
        └─► CASData (CAMS/KFin) or NSDLCASData (CDSL/NSDL) ─► map ─► upsert in the email's DB transaction
```

One parser, `cas`, serves `cams_cas`, `cdsl_cas` and `nsdl_cas`; it detects the type from casparser's result.

## 4. Mapping

### CAMS / KFintech (`CASData`)

| casparser | Our row |
|---|---|
| folio (+ AMC, PAN) | `account` kind `mf_folio`, identifier = folio, institution = AMC, owner = person by PAN |
| scheme | `instrument` kind `mutual_fund`, by ISIN (else AMFI code); `asset_class` from `type` (EQUITY→equity, DEBT→debt, else other; refined later from AMFI category); `plan` direct/regular from name |
| transaction | `investment_transaction` (table below) |
| valuation (date, NAV, value, cost) | `holding_snapshot` (units = close) + `price` (NAV on that date, source `file`) |

| casparser type | kind | amount (our sign: cash to you) |
|---|---|---|
| PURCHASE / PURCHASE_SIP | buy / sip | −amount |
| REDEMPTION | sell | +|amount| |
| SWITCH_IN(_MERGER) / SWITCH_OUT(_MERGER) | switch_in / switch_out (merger_in/out) | −amount / +|amount| |
| DIVIDEND_PAYOUT / DIVIDEND_REINVEST | dividend_payout / dividend_reinvest | +amount / 0 net (units added) |
| STAMP_DUTY_TAX / STT_TAX / TDS_TAX | tax | −amount, units null |
| SEGREGATION, GIFT_IN/OUT, REVERSAL | other, gift_in/out, reversal | as printed |
| MISC with no amount and no units (e.g. "\*\*\*Cancelled\*\*\*") | skipped | – |

Summary CAS (no transactions) → snapshots only.

### CDSL / NSDL (`NSDLCASData`)

| casparser | Our row |
|---|---|
| demat account | `account` kind `demat`, identifier = DP ID + client ID, institution = depository/DP |
| equity | `instrument` by ISIN: `INE…` → stock; `INF…` → ETF (gold ETF → asset class gold by name) |
| bond | `instrument` kind bond / SGB (name contains "SGB"), coupon, frequency, face value, maturity in `terms` |
| MF held in demat | `instrument` mutual_fund, snapshot under the demat account — then de-duplicated (§4.1) |
| "Mutual Fund Folios" section (no DP ID) | **same `mf_folio` account as CAMS** (matched by folio no.) → one snapshot per account/instrument/date, never double-counted |
| each holding | `holding_snapshot` as of statement end date (units, price, value) |
| NPS section (if present) | skipped here; NPS design owns it |

### 4.0 Gaps in casparser 1.4.1 (found on real statements)

| Gap | Handling |
|---|---|
| A CDSL CAS also lists the investor's **NSDL demat accounts** (e.g. Wint bonds); casparser drops them | Our reader (`read_nsdl_section`) takes the rows from the layout text (pdfplumber) and accepts them only if they add up exactly to the printed "NSDL Demat Accounts" total. Instrument names are ISIN placeholders until the Wint parser names them. |
| A fund whose ISIN wraps onto two lines is missed in CDSL's "Mutual Fund Folios" list | Accepted: the same holding comes from the CAMS CAS. |
| A CDSL CAS lists **NCDs among the equities** (ISIN `INE…07…`, name `ACME 9.57 10062025` = coupon, maturity ddmmyyyy), and casparser reads the coupon as the quantity | ISIN type `07` → `bond`/`debt`, coupon and maturity are taken from the name, and units are checked against the printed value (`_printed_units`; value 0 = redeemed). |
| Statements never say a holding is gone: it just stops being listed | `_close_unlisted`: what an earlier statement listed for an account (or, in the folio section, for an owner) and this one does not gets a zero-unit snapshot. |
| Instruments stored by an earlier parser version keep their old kind (e.g. an ETF as `mutual_fund`) | Each statement re-applies the ISIN/name classification (`_reclassify`). Bump `VERSION` to re-read old statements. |

### 4.1 Demat mutual funds are also in the CAMS CAS

The CAMS CAS lists demat-held funds as normal folios. On the statements this was designed against, every
demat fund that shares a scheme with CAMS matched **exactly one** CAMS folio on units, once CAMS units were
worked out for the CDSL statement date (the two statements are dated differently), and none of those folios
is in CDSL's non-demat list.

Rule, run after every CAS import (works whichever CAS arrives first):
1. For each MF snapshot under a demat account, take the same owner's `mf_folio` accounts that hold the same ISIN.
2. Compute each folio's units on the snapshot date: nearest CAMS snapshot ± transactions in between.
3. **Exactly one folio matches exactly** → it is the same holding: the snapshot moves to that folio account
   (which keeps the transaction history for XIRR), and the folio is marked `details.demat_account_id`.
4. No match, or more than one → kept separate and logged as "unmatched demat MF" (no guessing).

CDSL gives **no trade history** for stocks (holdings only). Stock buy prices will come later from a broker export.

## 5. Identity, duplicates and your edits

| Rule | How |
|---|---|
| Same CAS parsed twice, or overlapping monthly CAS | `investment_transaction.dedupe_key` = hash(folio, ISIN, date, type, units, amount, running balance); snapshots unique per (account, instrument, date) → upsert |
| Row you edited (`locked`) | Never overwritten |
| Row you deleted (`deleted_at`) | Never re-added (its dedupe key still exists) |
| Person | Matched by HMAC of PAN (key derived from the app encryption key). Unknown PAN → new person with name from the CAS (first one becomes "self"). PAN itself is never stored. |
| Institution, instrument | Get-or-create by name / ISIN; existing rows are not overwritten except to fill empty fields |
| Traceability | `source = gmail`, `source_ref = "<account_id>:<gmail_id>"` |
| Sanity check | casparser's `close` vs `close_calculated` mismatch and `parse_warnings` → logged as counts (no personal data) |

## 6. Code

```
app/parsers/cas.py        parse(email, ctx) → bool: PDF picking, casparser call, mapping, demat de-dup
app/domain/resolve.py     get_or_create person / institution / account / instrument  # reused by later parsers
```

- Parser signature becomes `parse(email, ctx)`; `ctx` holds the session, the source's passwords,
  `source_ref`, and the cipher (for PAN fingerprints).
- Dependency: `uv add casparser`.
- Tests: synthetic casparser outputs shaped like masked samples (no real data in the repo):
  mapping per type and sign, cancelled rows skipped, re-parse is idempotent, locked/deleted respected,
  CDSL non-demat folio merges with CAMS folio, wrong password → next one, not-a-CAS → ignored.
- Acceptance on real statements (done locally, never committed): after parsing, total MF value (CAMS) and demat value (CDSL) match the
  statement totals printed in the PDFs.

## 7. Decisions from review

1. CAMS password: entered once via the API.
2. When family members' CAS emails arrive in the mailbox → add each member's PAN as another `cdsl_cas` / `nsdl_cas` password.
3. Demat vs CAMS duplicates → §4.1.
