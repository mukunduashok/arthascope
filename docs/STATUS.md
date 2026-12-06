# ArthaScope — status

What the project can do and what is still open. It describes the software, not anyone's data: numbers about
a particular household belong in the running app, not in the repository. Doc index: [README.md](README.md);
running and testing: [development.md](development.md).

## Done

### Platform
- Docker Compose stack: Postgres 19 + pgvector, `migrate` (Alembic on start), FastAPI `api` (also serves the
  dashboard), `worker` (Gmail sync every 30 min, market prices daily at 21:30 IST).
- Several Gmail accounts, read-only. Emails are read, parsed and dropped, never stored. Only mail whose sender Gmail
  verified (DMARC, or aligned DKIM / SPF) and the source lists is parsed; the rest is shown as "Sender not verified".
  PDFs are read in a limited child process (200 pages, 20 MB, 60 s).
- Syncing: a regular sync reads only mail since the last one (1 day overlap); a newly connected account starts
  with the last 7 days (`ARTHASCOPE_INITIAL_LOOKBACK_DAYS`); **Backfill** (Data page: 3 months to 2 years; the API
  takes up to 10 years) reads older mail. The status endpoint says when a sync is running and the Data page
  polls only then (design 01).
- Deployment: API and worker run read-only, non-root, without capabilities and with a restricted database role;
  both have health checks; API responses are `no-store`; logs hold no query strings or database values;
  `/docs` is off unless `ARTHASCOPE_ENABLE_DOCS=true`. `tools/backup.sh` makes and restores encrypted backups
  (README: Backup, restore and upgrade). Optional daily encrypted backup to Google Drive (7 daily / 4 weekly / 6 monthly,
  verified by reading it back) with a restore offer on a fresh install (design 12; not yet tried against real Google). A tagged release publishes a multi-arch image to ghcr.io (not yet run).
- Gmail tokens and PDF passwords are encrypted. Several passwords per source (e.g. one per family member).
- Login is mandatory: a 6-digit PIN (chosen on first run) and optional passkeys (fingerprint, face or device
  unlock) added on the Data page; PIN reset is a host command (design 11). State-changing requests are also
  guarded against cross-site requests and unknown hosts (`core/origin.py`).
- File upload for statements: `POST /api/imports/{source}`; Groww exports (xlsx) at
  `POST /api/imports/broker/groww` (holdings statements and order histories, reconciled with the app and
  returned as a report). Both are on the Data page under "Upload a statement".
- Data model for planned features (design 02). Backend tests run against PostgreSQL; frontend tests with
  Vitest; CI runs both.

### Data sources

| Asset | Source |
|---|---|
| Bank accounts and cards | Bank alert emails (HDFC, SBI, ICICI, … — templates per bank, not per user) |
| Stocks, ETFs, bonds, demat MFs | CDSL CAS (incl. the NSDL section casparser misses) |
| Mutual funds (folios + transactions) | CAMS CAS ("Consolidated Account Statement" only) |
| Wint Wealth bonds | Wint emails |
| NPS | KFintech CRA statements (3 layouts, units reconcile exactly) |
| Stocks and funds (broker) | Groww xlsx exports |
| Prices | AMFI NAVs + NSE bhavcopy |

### Features
- **Net worth** (`GET /api/networth`): by asset class, type, account kind and owner; history (weekly from the
  first statement, then daily). Follows the profile picker and always counts every account. Duplicate demats
  and folios are counted once (one account per demat id / PRAN).
- **Overview**: cards for bank accounts, credit cards and wallets with this month's income / spending, and
  totals. **Customize** picks which accounts show and are totalled (default: all), household-wide (design 10).
- **Transactions**: inline category fixes (merchant memory), **search** (words, merchant, note, amount),
  **totals for the applied filter** (all-time when none; transfers and investments called out), **notes**.
- **Rename merchants** on the Transactions page (pencil beside the title): readable names instead of e.g. a masked UPI id,
  applied to all transactions of that merchant and remembered for future ones (design 10).
- **Nicknames** for bank accounts, wallets, credit cards and debit cards (Data → Accounts & owners).
- **Cards page**: credit card billing cycles from a per-card statement day, current and past cycles. Limit:
  card statements aren't read, so this is what each cycle added to the bill, not the card's balance or due date.
- **Categories**: rules, merchant memory, learning from your fixes, financial-coach CSV import.
- **Transfers**: own-account moves, card bills and investment payments aren't spending; the monthly summary
  splits them (between your accounts, card bills, sent to / received from others, invested).
- **Spending**: monthly summary and 12-month trend.
- **Data page**: every tile folds to its title (closed by default, remembered per browser); account groups start folded.
- **Dashboard** (designs 09, 10): Overview, Transactions, Cards, Spending, Net worth, Data; profile picker,
  hidden amounts, light / dark, phone layout (4 tabs plus "More"), installable PWA.

## Pending

### Needs the user
- A CAMS CAS (CAS – CAMS+KFintech, Detailed, Since inception) for each investor, and its password saved under
  `cams_cas` on the Data page.
- Optional: a full-history NPS statement for NPS history older than the monthly emails (`POST /api/imports/nps`).
- Google app status: in Testing mode Gmail must be reconnected every 7 days; move to "In production" before
  relying on it daily (design 01, risks).

### Data still to add
- EPF, PPF, FD, RD, gold, property (manual entry or file upload; no UI yet).
- Loans and card dues (liabilities): card statements would give due amounts and link bill payments to cards.

### Known behaviour
- Transactions no rule or merchant memory can place stay uncategorised until reviewed on the Transactions page
  (filter "Uncategorised only"), or until AI categorisation exists.
- New accounts aren't added to a customised Overview automatically (by design); tick them in Customize.

### Later phases
- AI and RAG: local model (Ollama), finance agents for advice, goals and rebalancing.
- Local-AI fallback for bank emails that no template matches (design 05, "Later").
- Remote access (e.g. Tailscale) and moving the server to another machine.
- Review findings: [BUGS.md](BUGS.md).
