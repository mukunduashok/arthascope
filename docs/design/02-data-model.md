# Design 02 — Data model

Status: **v1 — implemented in migration `0002`**; later columns, tables and data fixes by migrations `0003`–`0015` (see `backend/migrations/versions/`)
Goal: one model that covers everything we've planned (spending, all investments, planning, AI), so later
features add tables or JSON fields — not reshape existing ones.

## 1. What the model must support

| Area | Needs | Source of data |
|---|---|---|
| Spending (port of financial-coach) | Accounts, transactions, categories, merchants, tags, budgets, bills, follow-ups, CSV import | Bank alerts, financial-coach export, manual |
| Mutual funds | Full transaction history, units, NAV, XIRR, capital gains | CAMS/KFintech CAS (transactions), CDSL/NSDL CAS (holdings) |
| Stocks, ETFs, SGB, demat bonds | Holdings per month; later buy/sell history | CDSL/NSDL CAS; later broker export (Groww/Zerodha) |
| Bonds (Wint etc.) | Buy orders, coupons, repayments, maturity | Wint emails, demat CAS |
| NPS | Contributions (employer/employee), units per scheme, NAV | NPS statement PDF |
| EPF / PPF | Contributions, yearly interest, balance | Manual / yearly PDF |
| FD / RD | Principal, rate, compounding, maturity | Bank emails / manual |
| Gold, property, insurance, loans, credit cards | Manual value; loan EMIs and outstanding; premiums; card dues | Manual, bank alerts |
| Family | Holdings of spouse / kids / parents under one household | CAS PAN per folio |
| Market data | Instrument master, daily prices/NAV, TER/AUM/ratings, indices, FX | mfapi, AMFI, NSE, Yahoo |
| Analytics | Net worth history, allocation (actual vs target), XIRR, gains, tax | Computed |
| Planning | Goals linked to holdings, target allocation, SIPs/EMIs/premiums schedule | User + detection |
| AI | Chat history, RAG documents with embeddings, user facts (memory), agent runs, insights, feedback, notifications | Agents |
| Trust | Know where every row came from; never overwrite user edits; never resurrect deleted rows on re-parse | All |

## 2. Core decisions

| # | Decision | Why |
|---|---|---|
| 1 | **Everything you own is an `account`** (bank, card, wallet, cash, loan, demat, MF folio, NPS, EPF, PPF, FD, RD, bond platform, insurance, property, gold locker) | One place for owner, institution, status. Net worth = sum over accounts. |
| 2 | **Everything with a value is an `instrument`** — public (MF scheme, stock, bond, NPS scheme, index, FX) or private (your FD, PPF, EPF, property) | One valuation, allocation, and XIRR path for all asset types. |
| 3 | Two ledgers: **`cash_transaction`** (money in/out of cash-like accounts) and **`investment_transaction`** (units/value change of an instrument in an account). Linked when they are two sides of one event (SIP debit ↔ MF purchase). | Different shapes, but linked so spending reports skip investments. |
| 4 | **Snapshots** from statements: `balance_snapshot` (cash accounts) and `holding_snapshot` (instrument positions) | CDSL gives holdings only, no trades. Snapshots are the truth; transactions fill the gaps. |
| 5 | **`valuation`**: daily value per account+instrument, written by a job | Net-worth and allocation history is cheap to read and never changes after the fact. |
| 6 | Type-specific fields in **`details`/`terms` JSONB**, validated by Pydantic models per kind | New asset types and attributes need no migration. Query-critical fields (dates, amounts, asset class, maturity) stay real columns. |
| 7 | "Kind" fields are **strings validated in Python** (StrEnum), not Postgres ENUMs or CHECKs | Adding a kind needs no migration. |
| 8 | Money `NUMERIC(18,2)`, units `NUMERIC(24,8)`, prices/NAV `NUMERIC(20,6)`; `currency` on account and instrument | Exact money; ready for US stocks (FX rates are just instruments). |
| 9 | **Sign rules**: `cash_transaction.amount` < 0 = money left the account. `investment_transaction.amount` = cash flow to you (buy < 0, sell/dividend/coupon > 0); `units` > 0 adds to the holding. | XIRR works directly on `amount`. |
| 10 | **Provenance on every imported row**: `source` (gmail/file/manual/api/system) + `source_ref` (gmail id, file sha256) + `dedupe_key` unique per account | Re-parsing is idempotent; every number is traceable. |
| 11 | **`locked`** (user edited — parsers never overwrite) and **`deleted_at`** (soft delete — parsers never re-insert) | Replaces financial-coach's tombstones; re-parse is safe. |
| 12 | One household, many **`person`s**; accounts have an owner. No multi-tenant `user_id`. | Family view without multi-user complexity. |
| 13 | **PAN is never stored** — only an HMAC (to match CAS folios to a person) and the last 4 for display. Folio / DP / PRAN / account last-4 stored as-is (needed for display and matching; disk is encrypted). | Least sensitive data. |
| 14 | Embeddings: `vector` **without fixed size** + `embedding_model` column, exact search for now | Switching embedding model needs no migration. At our size (< 100k chunks) exact search is fast; an HNSW index can be added later without changing tables. |
| 15 | Hybrid search: generated `tsvector` column + GIN index on chunks | Keyword + meaning search in one SQL query. (`pg_trgm` fuzzy matching is not needed yet — ISIN/AMFI codes and merchant aliases cover matching; it is an index-only addition later.) |
| 16 | IDs: `BIGINT` identity; `created_at`/`updated_at` on editable tables | Single server, no offline merge; simplest. |

## 3. Tables

```mermaid
erDiagram
  person ||--o{ account : owns
  institution ||--o{ account : "held at"
  institution ||--o{ instrument : "issues/manages"
  account ||--o{ cash_transaction : ""
  account ||--o{ balance_snapshot : ""
  account ||--o{ investment_transaction : ""
  account ||--o{ holding_snapshot : ""
  account ||--o{ valuation : ""
  instrument ||--o{ investment_transaction : ""
  instrument ||--o{ holding_snapshot : ""
  instrument ||--o{ price : ""
  instrument ||--o{ instrument_metric : ""
  cash_transaction |o--o{ investment_transaction : "same event (one debit can fund many SIPs)"
  category ||--o{ cash_transaction : ""
  merchant ||--o{ cash_transaction : ""
  merchant ||--o{ merchant_alias : ""
  goal ||--o{ goal_link : ""
  goal_link }o--|| account : ""
  conversation ||--o{ message : ""
  document ||--o{ chunk : ""
  agent_run ||--o{ insight : ""
  insight ||--o{ notification : ""
```

### Household & reference
| Table | Purpose | Key columns |
|---|---|---|
| `person` | You and family members | name, relation, date_of_birth, pan_hmac (unique), pan_last4, is_primary, risk_profile |
| `institution` | Banks, brokers, AMCs, RTAs, depositories, insurers, employers, PFMs, platforms | name, kind, website |
| `app_setting` | Household settings (tax regime, emergency-fund months, alert prefs). In use: `overview_account_ids` (design 10) | key, value JSONB |
| `auth_credential` | The owner's PIN (scrypt hash) and the failed-attempt throttle; one row (design 11) | id, pin_hash, failed_attempts, locked_until |
| `auth_session` | Signed-in browsers; only the SHA-256 of the cookie token | token_hash, last_seen_at |
| `auth_passkey` | WebAuthn credentials (public key only) | credential_id, public_key, sign_count, name |

### Accounts & spending
| Table | Purpose | Key columns |
|---|---|---|
| `account` | Anything you own or owe | owner_id, institution_id, kind, name, nickname (user's own name, shown instead of `name`), identifier (folio/DP-client/PRAN/UAN/last-4), currency, opened_on, closed_on (null = active), details JSONB (IFSC, `statement_day` of a credit card, `debit_cards` suffixes with `debit_card_nicknames`, loan terms, policy terms…) |
| `balance_snapshot` | Balance of a cash-like account at a time | account_id, as_of, balance, source |
| `category` | Two-level categories | parent_id, name, kind (expense/income/transfer/investment), is_default |
| `merchant`, `merchant_alias` | Normalised merchants; `merchant_alias` holds their normalised alternative names | merchant: display_name, upi_id, default category, category_from (the remembered category applies to transactions from this date on; null = all dates); merchant_alias: merchant_id, alias_norm |
| `tag`, `cash_transaction_tag` | Your own labels on transactions (`#online`, `#trip-munnar`), any number beside the one category (design 10) | tag: name (≤ 50, unique whatever the case, stored without `#`); cash_transaction_tag: cash_transaction_id, tag_id (both `ON DELETE CASCADE`, so deleting a tag takes it off its transactions) |
| `cash_transaction` | Money in/out | account_id, occurred_on, occurred_at (the time in the alert, else when its email arrived if that was on `occurred_on` in India, else null; design 05), amount, description, raw_description, counterparty, counterparty_vpa, payment_method, reference (UTR), balance_after, merchant_id, category_id, category_source (rule/merchant/match/ai/user/import), counter_account_id (own account for transfers), exclude_from_reports, notes, provenance, locked, deleted_at |
| `follow_up` | Reminder on a transaction (e.g. reimbursement due) | cash_transaction_id, title, due_on, status |
| `parse_correction` | Your fixes to parsed data, used as examples to improve parsers/LLM prompts | source, source_ref, field, parsed_value, corrected_value |

### Investments & market data
| Table | Purpose | Key columns |
|---|---|---|
| `instrument` | Security master + private assets | kind, name, isin, amfi_code, nse_symbol, bse_code, asset_class, category, plan (direct/regular), option (growth/idcw), issuer_id, currency, maturity_date, is_private, terms JSONB (coupon, frequency, face value, rate, compounding, lock-in…) |
| `instrument_metric` | Time-varying facts: TER, AUM, rating, equity %, interest rate per FY | instrument_id, metric, as_of, value, text_value |
| `price` | Daily close/NAV, manual valuations, FX rates | instrument_id, price_date, price, source |
| `investment_transaction` | Buy/sell/SIP/switch/dividend/coupon/repayment/contribution/interest/charges/tax | account_id, instrument_id, trade_date, kind, units, price, amount, charges, cash_transaction_id, details JSONB (employer/employee split…), provenance, locked, deleted_at |
| `holding_snapshot` | Position as stated by a statement | account_id, instrument_id, as_of, units, price, value, cost, source |
| `valuation` | Daily computed value history | as_of, account_id, instrument_id (null for cash), units, price, value, invested |

### Planning
| Table | Purpose | Key columns |
|---|---|---|
| `goal` | Retirement, house, education, emergency fund… | owner_id, kind, name, target_amount (today's money), target_date, inflation_pct, priority, status |
| `goal_link` | Which holdings fund a goal | goal_id, account_id, instrument_id (optional), share_pct |
| `allocation_target` | Target mix (household or per goal) | goal_id (null = household), asset_class, target_pct, band_pct |
| `budget` | Monthly limit per category | category_id, amount, starts_on, ends_on |
| `recurring_item` | Regular payments and income you entered (design 08). Used: name, category_id, amount (< 0 payment), frequency (weekly to yearly), next_due_on (next unpaid due date; overdue until marked done), starts_on (anchor the due dates are counted from), kind (`other`). The other columns are unused | kind, account_id, instrument_id, merchant_id, amount, frequency, interval, day_of_month, next_due_on, auto_detected, confidence, reminder_days, active |

### AI
| Table | Purpose | Key columns |
|---|---|---|
| `conversation`, `message` | Chat history | role, content, tool_calls JSONB, model |
| `document`, `chunk` | RAG knowledge (statement summaries, fund factsheets, tax rules, notes) | content, embedding vector, embedding_model, tsv (generated), metadata JSONB |
| `user_fact` | Long-term memory ("prefers low risk", "house purchase in 2029") | kind, fact, source (user/inferred), confidence, valid_until |
| `agent_run` | Every agent execution (observability) | agent, trigger, status, model, tokens, started/finished, error |
| `insight` | Suggestions, alerts, monthly reports | agent_run_id, kind, title, body, severity, data JSONB (numbers used), status (new/seen/accepted/dismissed/done), feedback, dedupe_key |
| `notification` | Delivery of insights (Telegram first) | insight_id, channel, status, sent_at |

### Ingestion (from design 01, unchanged) + one addition
`gmail_account`, `email_source`, `pdf_password`, `processed_email`, and new **`imported_file`** (sha256, kind, status, parser_version) — same role as `processed_email` for uploaded PDFs/CSVs. File content is not stored.

## 4. How common cases map

| Case | Rows |
|---|---|
| SIP of ₹5,000 | `cash_transaction` −5000 (category Investment) ↔ `investment_transaction` kind=sip, units +x, amount −5000 |
| Wint bond buy | `instrument` (ISIN, coupon 12%, maturity, face value in `terms`) + `investment_transaction` buy, units 2, amount −20106.44, charges 0 |
| Bond coupon / repayment | `investment_transaction` coupon / principal_repayment, amount > 0 |
| NPS monthly contribution | `investment_transaction` contribution per scheme, `details` = {employer, employee} |
| CDSL monthly CAS | `holding_snapshot` per stock/ETF/SGB; new instruments created by ISIN |
| FD | private `instrument` (rate, compounding, payout in `terms`, maturity_date) + deposit `investment_transaction`; valued by accrual |
| EPF | `account` (UAN) + private `instrument`; contributions + yearly interest as transactions; rate per FY in `instrument_metric` |
| Home loan | `account` kind=loan (terms in `details`); EMIs = `cash_transaction` from bank with counter_account_id = loan; outstanding in `balance_snapshot` (negative) |
| Credit card bill payment | Two `cash_transaction`s (bank −, card +) with counter_account_id → not counted as spend |
| Property / physical gold | private `instrument` + manual `price` entries |
| US stock (future) | `instrument` currency USD + FX instrument `USDINR` in `price` |

## 5. Deliberately not created now (add-only later, no reshaping)

| Future need | How it will be added |
|---|---|
| Fund portfolio holdings (overlap analysis) | New `fund_holding` table → FK to `instrument` |
| Corporate actions (split, bonus, merger) for trade-level stock history | New table, when broker tradebook import arrives |
| Split transactions (one payment, many categories) | New child table of `cash_transaction` |
| HNSW vector index | `CREATE INDEX` only |
| Fuzzy name search (`pg_trgm`) | `CREATE EXTENSION` + index only |
| Tax lots / capital gains | Computed from transactions (FIFO), not stored |

All of these are **new tables or indexes** — existing tables and data stay as they are.

## 6. Migration rules

- Alembic only; every migration reviewed and tested on an empty DB and with `alembic check`.
- Additive changes preferred (new table / nullable column / new JSON key).
- New "kinds" are code-only changes (decision 7).
