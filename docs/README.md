# ArthaScope docs

Where to look. Keep this page and the design doc of what you change up to date.

| I want to… | Read |
|---|---|
| Run, test, build, migrate, add an endpoint or page | [development.md](development.md) |
| Understand one area | the design doc below |
| Call the API | <http://localhost:8000/docs> (generated; off unless `ARTHASCOPE_ENABLE_DOCS=true`; the design docs say what each endpoint means) |

## Design docs (`design/`)

| Doc | Area | Main code |
|---|---|---|
| [01 Gmail ingestion](design/01-gmail-ingestion.md) | OAuth, sources, incremental sync and backfill, passwords, sync status | `gmail/`, `ingest/` (incl. `sender_auth.py`), `pdfsandbox/`, `parsers/pdf.py`, `api/gmail.py`, `worker.py` |
| [02 Data model](design/02-data-model.md) | Every table and the rules behind them | `db/models/`, `migrations/` |
| [03 CAS parser](design/03-cas-parser.md) | CDSL / NSDL / CAMS statements | `parsers/cas*.py` |
| [04 Wint & NPS](design/04-wint-nps-parsers.md) | Wint bond emails, NPS statements | `parsers/wint.py`, `parsers/nps.py` |
| [05 Bank alerts](design/05-bank-alerts.md) | Per-bank email templates, Amazon Pay balance emails | `parsers/bank.py`, `parsers/amazon_pay.py` |
| [06 Prices & net worth](design/06-prices-and-networth.md) | AMFI / NSE prices, valuation, history | `market/`, `analytics/networth.py`, `api/networth.py` |
| [07 Categories](design/07-categories.md) | Rules, merchant memory, financial-coach import, suggestion pilot | `domain/categorize.py`, `domain/fincoach_import.py`, `domain/category_suggest.py` |
| [08 Transfers & summary](design/08-transfers.md) | What isn't spending; the monthly summary, last month against usual, regular payments | `domain/transfers.py`, `analytics/spending.py`, `analytics/recurring.py` |
| [09 Dashboard UI](design/09-dashboard-ui.md) | Pages, profiles, hidden amounts, layout | `frontend/src/` |
| [10 Nicknames, card cycles, overview choice, notes, search, tags, export](design/10-accounts-cards-overview.md) | Account nicknames, credit card cycles, which accounts the Overview shows, transaction search / totals / notes / times, tags, Excel and PDF export | `analytics/cards.py`, `analytics/overview.py`, `analytics/transactions.py`, `analytics/export.py`, `domain/tags.py`, `api/cards.py`, `api/transactions.py`, `api/tags.py` |
| [12 Drive backup](design/12-drive-backup.md) | Daily encrypted backup to Google Drive; restore on a fresh install | `backup/`, `api/backup.py`, `tools/backup-sidecar.sh`, `tools/restore-*.sh`, `frontend/src/features/auth/RestoreFromDrive.tsx` |
| [11 Authentication](design/11-authentication.md) | PIN, passkeys, sessions, lockout, PIN reset | `domain/auth.py`, `domain/passkeys.py`, `api/auth.py`, `app/cli.py`, `frontend/src/features/auth/` |

## Code map

```
backend/app/
  main.py, web.py, worker.py   app + UI serving; Gmail sync (30 min) and prices (21:30 IST) schedule
  core/                        config (env), crypto, origin guard (Host / cross-site), API headers, log filters,
                               worker heartbeat, time (IST)
  db/                          models/ (by area), session, enums, locks (advisory locks)
  cli.py                       host commands: reset the PIN, evaluate category suggestions (`python -m app.cli …`)
  api/                         HTTP only: auth, accounts, backup, cards, gmail, imports, networth, overview, recurring,
                               reports, tags, transactions; shared helpers in deps.py
  domain/                      business rules and shared persistence (accounts, categorize, tags, transfers,
                               holdings, reconcile, resolve, classify, auth, passkeys, groww/, broker & fincoach imports)
  analytics/                   read-side reports built as dataclasses: networth, spending, recurring, overview, cards, transactions;
                               export (the transaction list as an Excel or PDF file)
  gmail/                       Google only: oauth, client, sync (per account), jobs (all accounts), sources
  backup/                      Drive backup: Drive client, retention, worker cycle, restore preparation, state
  ingest/                      run a parser on an email or an upload and record the outcome
  parsers/                     bank, amazon_pay, cas*, nps, wint, groww, fincoach: read documents, no domain imports;
                               pdf.py runs PDF reads in the child process of pdfsandbox/
  pdfsandbox/                  the limited child process that reads untrusted PDFs (imports nothing else of the app)
  market/                      price feeds
backend/migrations/versions/   Alembic, 0001–0015
backend/tests/                 pytest against PostgreSQL (see development.md)
Makefile                       every task (setup, dev, format, lint, test, build, release…); CI and the release call these
tools/                         backup.sh (encrypted backup / restore), Dockerfile + backup-sidecar.sh + restore-apply.sh (the tools image), mask_samples.py (mask samples before sharing)
.github/                       CI, release (ghcr.io image), Dependabot, issue / PR templates
frontend/src/
  App.tsx, main.tsx            routes (one lazy chunk per page), providers
  api/                         generated schema.ts, client, keys.ts, queries/<feature>.ts
  features/                    overview, transactions, cards, spending, networth, data, auth (sign-in)
  components/layout, ui        shell, nav (nav.ts lists the pages), shared widgets
  lib/                         formatting, profile, privacy, theme
```

## API map

| Area | Endpoints | Design |
|---|---|---|
| Gmail | `/api/gmail/*`: connect, callback, status (`syncing`), accounts, sources, passwords, emails, `POST sync?backfill_days=` | 01 |
| Imports | `POST /api/imports/{source}`, `/api/imports/broker/groww`, `/api/categories/import-fincoach` | 01, 03, 04, 07 |
| Accounts & people | `/api/accounts` (list, patch nickname / owner / statement day, merge, debit-card nickname), `/api/people` | 02, 10 |
| Transactions | `/api/transactions` (filters, `q`), `/api/transactions/summary`, `/api/transactions/export?format=xlsx\|pdf`, `…/{id}/category`, `…/{id}/notes`, `…/{id}/tags`, `…/{id}/merchant`, `…/{id}/excluded`, `DELETE …/{id}`, `/api/categories`, `POST /api/categories/refresh` | 07, 10 |
| Tags | `/api/tags` (list with counts, add), `PATCH` / `DELETE /api/tags/{id}` (rename, delete) | 10 |
| Cards | `/api/cards`, `/api/cards/{id}/cycles` | 10 |
| Overview | `/api/overview`, `/api/overview/accounts` (the account choice) | 09, 10 |
| Spending | `/api/spending/summary`, `/api/spending/trend`, `/api/spending/insight` | 08 |
| Regular payments | `/api/recurring` (list, add, change, remove), `POST` / `DELETE …/{id}/done` (mark done, undo) | 08 |
| Net worth | `/api/networth`, `/history`, `POST /history/rebuild` | 06 |
| Drive backup | `/api/backup/*`: status, connect, `DELETE connection`, `POST run`; open: callback (the Google redirect) and the first-run restore: `restore/status`, `restore/connect`, `restore/backups`, `POST restore/prepare` | 12 |
| Auth | `/api/auth/*`: status, setup, login, logout, pin, passkeys (all other routes need the login) | 11 |
| Health | `/api/health` (open) | |
