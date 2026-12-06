# Working on ArthaScope

Personal finance app: FastAPI + PostgreSQL (pgvector) backend in `backend/`, React dashboard in `frontend/`,
docs in `docs/`. Read [README.md](README.md) and [engineering_guidelines.txt](engineering_guidelines.txt) first;
follow the guidelines (simple, no speculative abstractions, no N+1 queries, typed code).

## Where to find help

Start at [docs/README.md](docs/README.md): it has the doc index, a code map and an API map.

| Need | Go to |
|---|---|
| What works, what's pending, live figures | [docs/STATUS.md](docs/STATUS.md) |
| Run, test, migrate, rebuild, add an endpoint / column / page / parser, check a change live | [docs/development.md](docs/development.md) |
| How an area works and why | [docs/design/](docs/design) (list and code locations in docs/README.md) |
| Gmail sync, backfill, sources, passwords | [design 01](docs/design/01-gmail-ingestion.md) |
| Tables, columns, `details` JSON keys | [design 02](docs/design/02-data-model.md) |
| Statement and email parsers | designs [03](docs/design/03-cas-parser.md), [04](docs/design/04-wint-nps-parsers.md), [05](docs/design/05-bank-alerts.md) |
| Prices, net worth, history | [design 06](docs/design/06-prices-and-networth.md) |
| Categories, transfers, spending summary | designs [07](docs/design/07-categories.md), [08](docs/design/08-transfers.md) |
| Dashboard pages, profiles, hidden amounts, layout | [design 09](docs/design/09-dashboard-ui.md) |
| Drive backup, restore on a fresh install | [design 12](docs/design/12-drive-backup.md) |
| Nicknames, credit card cycles, Overview account choice, transaction search / totals / notes | [design 10](docs/design/10-accounts-cards-overview.md) |
| Known findings | [docs/BUGS.md](docs/BUGS.md) |
| API reference | <http://localhost:8000/docs> (running app; needs `ARTHASCOPE_ENABLE_DOCS=true` in `.env`) |

## Environment: ask before working around it

- Tests and the app need Docker (PostgreSQL). If `docker ps` fails or the `arthascope-db-1` container is not
  running, **stop and ask the user to start Docker**. Do not skip database tests, mock the database, or
  substitute SQLite.
- Never print, copy or commit values from `.env` (Google client secret, encryption key, DB password). Files named
  `.env*` cannot be edited; tell the user what to add instead.
- The test database URL is built from the `POSTGRES_PASSWORD` in `.env` (setup in
  [docs/development.md](docs/development.md#test-database)). A run with skipped tests is not a passing run.
- `ARTHASCOPE_DATABASE_URL` has no default; set it (or let `docker compose` do so) for anything that starts the app.
- The running containers may hold real financial data. Test live behaviour through the API or dashboard, and
  undo anything you create or change there.

## Checks to run before finishing

Backend (from `backend/`; all must pass, with **zero skipped** tests):

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests && uv run pytest -q -rs
```

Frontend (from `frontend/`): `npm run check && npm test`. After changing an API model or endpoint response, run
`npm run gen:api` and commit the regenerated `src/api/schema.ts`.

The Docker `api` container runs the image built earlier; to check behaviour end to end rebuild it
(`docker compose up -d --build api`; a new migration needs `docker compose up -d --build`) or ask the user.

## Code rules specific to this repo

- Dependencies: `uv add <package>` only; never edit `backend/pyproject.toml` by hand. The masking script uses
  `uv lock --script tools/mask_samples.py` and runs with `uv run --locked`.
- Layering: `api/` handles HTTP only (request/response, status codes, shared helpers in `api/deps.py`); business and
  reporting rules live in `domain/` and `analytics/` (reports are built there as dataclasses; the handler only maps
  them onto the response model). `parsers/` read files (no `domain/` import of them); `ingest/` runs a parser on an
  email or an uploaded file and records the outcome; `gmail/` only talks to Google. Shared persistence helpers
  live in `domain/` (e.g. `domain/holdings.py`); India time (`IST`, `today_ist()`) is in `core/time.py`.
- Transactions: `domain/` and `analytics/` functions flush and never commit; the entry point (route handler, worker or
  job, `ingest/`, `gmail/`) commits once. Jobs that must not overlap use the PostgreSQL advisory locks in
  `db/locks.py`. The API runs as one process (Google sign-in state is in memory).
- Endpoints that read uploads or do blocking database/CPU work are plain `def` (FastAPI runs them in the
  threadpool); use `UploadFile.file`, not `await file.read()`. Long jobs run as background tasks.
- State-changing endpoints are protected by `app/core/origin.py` (Host and cross-site checks); keep new routes
  behind it and never add permissive CORS.
- Functions with several same-typed parameters (dates, units, prices, ids) take keyword-only arguments.
- Money and units are `Decimal`; never float. Soft-deleted rows (`deleted_at`) are excluded from every read.
- Show `Account.display_name` (nickname, else statement name) wherever an account is named to the user.
- Schema changes need an Alembic migration (the migration test compares models with migrations).
- Frontend: one page per `features/<name>/` folder, hooks in `api/queries/`, money through `useFormat` / `Money`
  (amounts can be hidden), pages listed in `components/layout/nav.ts` (the first four are phone tabs).
- Add tests with the change (a few focused cases, in the existing `backend/tests/test_*.py` files and next to
  the frontend model they cover). Tests use synthetic data only: no real statements, PANs, account numbers or
  emails.

## Keeping docs current

A change is not done until its docs are: update the design doc of the area, [docs/STATUS.md](docs/STATUS.md)
for anything a user can see (and its counts, if you changed them), and the tables in
[docs/README.md](docs/README.md) when you add a doc, router, page or table. If a statement in a doc no longer
matches the code or the running system, fix the doc in the same change.

## Tracking findings

[docs/BUGS.md](docs/BUGS.md) lists open findings (fixed ones are removed). Verify a finding against the code before fixing it; when
fixing, make the change complete (code, tests, docs) and update the relevant design doc in `docs/design/`.
