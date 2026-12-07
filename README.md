# ArthaScope

Personal finance + investments assistant. Runs on a home server; data stays on your machine.

> **Disclaimer.** ArthaScope is personal finance tooling, not financial, tax or investment advice. Figures come from
> parsed statements and emails and may be incomplete or wrong; verify them against your official statements. It
> handles sensitive data (bank and investment records, Gmail access, PDF passwords): run it only on a machine you
> trust, and mask any screenshots or sample files you share. Provided "as is" under the [MIT licence](LICENSE);
> report vulnerabilities as described in [SECURITY.md](SECURITY.md).

- Contributing: [CONTRIBUTING.md](CONTRIBUTING.md) (no real financial data in issues, PRs, tests or screenshots; mask samples with the tool below) · [SECURITY.md](SECURITY.md)
- Docs: [docs/README.md](docs/README.md) · design docs: [docs/design](docs/design)
- Backend (FastAPI, Postgres + pgvector, Gmail ingestion): [backend](backend)
- Dashboard UI (React PWA, served by the API): [frontend](frontend)
- Sample masking tool: [tools/mask_samples.py](tools/mask_samples.py) (run with `uv run --locked`; dependencies
  are pinned in `tools/mask_samples.py.lock`)

## Run with Docker Compose

1. Create `.env` in this folder (never commit it; start from [.env.example](.env.example)):

   | Variable | Value |
   |---|---|
   | `POSTGRES_PASSWORD` | Any strong password: the database owner, used only by `db` and `migrate` |
   | `ARTHASCOPE_APP_DB_PASSWORD` | Another strong password, for the restricted database role (`arthascope_app`) that the API and worker connect as. `migrate` creates the role and sets this password on every start. |
   | `ARTHASCOPE_ENCRYPTION_KEY` | Generate once: `make key` (without a clone, see Images below). Keep a safe copy — losing it means reconnecting Gmail and re-entering PDF passwords. |
   | `ARTHASCOPE_GOOGLE_CLIENT_ID` / `ARTHASCOPE_GOOGLE_CLIENT_SECRET` | Google Cloud → APIs & Services → Credentials → OAuth client ID (Web application) |
   | `ARTHASCOPE_GOOGLE_REDIRECT_URI` | `http://localhost:8000/api/gmail/callback` (must match the OAuth client exactly) |
   | `ARTHASCOPE_ALLOWED_HOSTS` | Optional. Other host names you open the dashboard by (comma-separated); requests with an unknown `Host` header are refused. `localhost` and the redirect URI's host are always allowed. |
   | `ARTHASCOPE_INITIAL_LOOKBACK_DAYS` | Optional, default `7`: how far back a newly connected Gmail account's first sync reads. Later syncs read from the last sync; use Backfill for older mail. |
   | `ARTHASCOPE_SYNC_INTERVAL_MINUTES` | Optional, default `30` |
   | `ARTHASCOPE_ENABLE_DOCS` | Optional, default off: serve `/docs`, `/redoc` and `/openapi.json` |

   Then `chmod 600 .env`. Compose passes each container only the variables it needs, and the API and worker
   run as a non-root user, with a read-only filesystem and no extra capabilities, with a role that cannot alter the schema.

2. Google Cloud setup (once): enable the **Gmail API**; OAuth consent screen → add scope
   `gmail.readonly`, add yourself as a test user (Testing mode: reconnect every 7 days).
3. `make dev` (`docker compose up -d --build`; `make help` lists every task)
4. Open the dashboard at <http://localhost:8000> → **Data** → **Connect**, and approve (or open
   <http://localhost:8000/api/gmail/connect> directly). Repeat to add more Gmail accounts
   (Google asks which account to use). Sync runs at start and every 30 minutes; a new account
   first reads the last 7 days, so run a Backfill (Data page, or below) for older mail.
   - Disconnect one: `curl -X DELETE localhost:8000/api/gmail/accounts/<id>` (ids are in status)
   - Status: <http://localhost:8000/api/gmail/status>
   - Sync now: `curl -X POST localhost:8000/api/gmail/sync`
   - Backfill 2 years: `curl -X POST "localhost:8000/api/gmail/sync?backfill_days=730"`
   - API docs: <http://localhost:8000/docs> (off by default; set `ARTHASCOPE_ENABLE_DOCS=true` in `.env`)
5. PDF passwords (CAS, NPS), one per family member, e.g.:
   `read -rs PW; curl -X PUT localhost:8000/api/gmail/passwords/cdsl_cas -H 'Content-Type: application/json' -d "{\"label\":\"Me\",\"password\":\"$PW\"}"; unset PW`
6. Categories: learn from your financial-coach export once:
   `curl -X POST localhost:8000/api/categories/import-fincoach -F "file=@fincoach-export.csv"`;
   review the rest at `/api/transactions?uncategorised=true`. Monthly summary: `/api/spending/summary?month=2026-11`.
7. Net worth: <http://localhost:8000/api/networth> (prices refresh daily at 21:30 IST), history at `/api/networth/history`.

## Images

`make release VERSION=1.2.3` tags `v1.2.3` on an up-to-date `main` and pushes the tag, which runs
[.github/workflows/release.yml](.github/workflows/release.yml): it builds the image
for amd64 and arm64, fails on fixable HIGH / CRITICAL vulnerabilities (Trivy), and publishes
`ghcr.io/<owner>/arthascope:1.2.3`, `:1.2` and `:latest` with an SBOM and provenance, using the workflow's own
token. It does the same for `ghcr.io/<owner>/arthascope-tools` (the Postgres image plus the backup and restore
scripts, [tools/Dockerfile](tools/Dockerfile)) and attaches `docker-compose.yml`, pinned to that version, to the GitHub
release. The compose file in the repository is that file: it only names published images (no `build:`, no host mounts).

**Running a release without a clone:** in an empty folder download `docker-compose.yml` from the release page, create
`.env` next to it (the table above; generate the key with
`docker run --rm ghcr.io/<owner>/arthascope:1.2.3 python -c "from app.core.crypto import generate_key; print(generate_key())"`),
then `docker compose up -d`. To upgrade, download the newer release's file and run `docker compose up -d`. Restoring
from Drive without a clone: see below.

**From a clone**, [docker-compose.override.yml](docker-compose.override.yml) (merged automatically) builds both images
from the source and publishes the database port on `127.0.0.1`, so `make dev` works as before. To run
the published images from a clone instead, use `docker compose -f docker-compose.yml up -d` (set
`ARTHASCOPE_VERSION=1.2.3` in `.env` to pin one). To build the app image yourself without compose, the UI is a second
build context:

```bash
docker buildx build --build-context frontend=./frontend -t arthascope backend
```

Base images are pinned by digest; Dependabot proposes updates.

## Backup, restore and upgrade

**Automatic backup to Google Drive** (Data page → *Backup to Google Drive*, design 12): a full database backup,
encrypted with `ARTHASCOPE_ENCRYPTION_KEY`, goes once a day to a hidden folder of the Google account you choose
(your first Gmail account is suggested). It keeps the last 7 days, 4 weeks and 6 months. One-time setup in Google
Cloud: enable the **Google Drive API** and add `<your redirect host>/api/backup/callback` (for the default
`http://localhost:8000/api/backup/callback`) as another authorised redirect URI of the same OAuth client; the page shows the exact
value. The page also shows the last backup and warns when none succeeded for 2 days. "Back up now" runs one at once.

**Restoring on a new or wiped install** (only needed if the data is lost: a container crash alone does not lose it):
put the same `.env` in place (same `ARTHASCOPE_ENCRYPTION_KEY` and the **same Google client id and secret**), run
`docker compose up -d`, open the dashboard and choose *Restore from Google Drive* on the first screen. Sign in to
Google, pick a backup, then run `make restore-drive` (`tools/restore-from-drive.sh`) as the screen says. Without a clone, run the same steps
by hand in the folder with `docker-compose.yml` and `.env`:

```bash
docker compose stop api worker backup
docker compose --profile tools run --rm restore
docker compose run --rm migrate
docker compose up -d
```

The `restore` step refuses to run unless the file is a plain dump written by the app and the database has no PIN yet.
Your old PIN works again; reconnect
Gmail if the Data page asks. Skipping the offer and setting a PIN starts empty.

**Manual encrypted backups** (independent of Drive):

Everything the app knows lives in the `pgdata` volume, apart from two secrets that are **not** in the database:
`ARTHASCOPE_ENCRYPTION_KEY` (without it the saved Gmail tokens and PDF passwords in a restored database cannot be
read: you reconnect Gmail and re-enter passwords) and `.env`. Keep a copy of those apart from the backups.

- **Back up** (the database is not stopped; the file is encrypted with a passphrase you keep in a `chmod 600` file):

  ```bash
  make backup   # PASSPHRASE_FILE=~/.arthascope-backup-passphrase BACKUP_DIR=~/arthascope-backups by default
  ```

  It writes `arthascope-<date>.dump.enc` and keeps the newest 14 (`KEEP=30 tools/backup.sh …` to change). Run it
  from cron or a systemd timer (for example daily), and copy the files off the machine, for example to Google Drive
  (upload the `.enc` file by hand or with a tool you trust). The passphrase must not travel with the backup.
- **Restore** into a new database, check it, then switch over (the script refuses to touch an existing database):

  ```bash
  tools/backup.sh restore ~/.arthascope-backup-passphrase ~/arthascope-backups/arthascope-<date>.dump.enc arthascope_restored
  ```

  To make the restored copy the live one on a new host: bring the stack up once (`docker compose up -d db`),
  restore with the default name `arthascope` (the database must not exist yet: on a new host it does not, so run
  `docker compose exec db dropdb -U arthascope arthascope` first if the empty one from the first start is there),
  put the old `.env` (same encryption key) in place, then `docker compose up -d`.
- **Upgrade:** take a backup first. `migrate` runs `alembic upgrade head` on every start, so pulling a new version
  and running `make dev` (`docker compose up -d --build`) migrates the data in place. Downgrades are not supported on real data:
  to go back, restore the backup taken before the upgrade.

Design docs: [01 Gmail](docs/design/01-gmail-ingestion.md) · [02 data model](docs/design/02-data-model.md) ·
[03 CAS](docs/design/03-cas-parser.md) · [04 Wint & NPS](docs/design/04-wint-nps-parsers.md) ·
[05 bank alerts](docs/design/05-bank-alerts.md) · [06 prices & net worth](docs/design/06-prices-and-networth.md) ·
[07 categories](docs/design/07-categories.md) · [08 transfers & summary](docs/design/08-transfers.md) ·
[09 dashboard UI](docs/design/09-dashboard-ui.md) ·
[10 nicknames, card cycles, overview choice, notes, search](docs/design/10-accounts-cards-overview.md),
[11 authentication](docs/design/11-authentication.md) ·
[12 Drive backup](docs/design/12-drive-backup.md)

All docs: [docs/README.md](docs/README.md) (index, code map, API map) ·
[developing](docs/development.md)

## Develop

Everything is a `make` target (`make help` lists them; they need Docker, [uv](https://docs.astral.sh/uv/) and Node 22+):

```bash
make setup           # install the backend and frontend dependencies
make dev             # build and start the whole stack (http://localhost:8000)
make dev-frontend    # dashboard with hot reload (http://localhost:5173, proxies /api to :8000)
make format          # fix formatting (ruff, biome)
make check           # what CI checks: lint, tests, API types, compose files
make test-backend ARGS="tests/test_networth.py -k rebuild"   # one part of the tests
```

Tests need PostgreSQL: `make test-backend` starts the compose `db` service, creates the `arthascope_test` database
and builds the URL from `POSTGRES_PASSWORD` in `.env` (or uses `ARTHASCOPE_TEST_DATABASE_URL` if you set it, as CI
does). They never contact Google. Without that URL the database tests are skipped locally, and fail when `CI` is
set. The CI workflow ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs the same targets against a
PostgreSQL service. After changing an API model run `make api-types` and commit `frontend/src/api/schema.ts`.

Every `/api` route except `/api/health` and `/api/auth/*` needs the login cookie; see
[design 11](docs/design/11-authentication.md). Browsers can't drive the API from other sites: state-changing requests with a cross-site `Origin` /
`Sec-Fetch-Site` get a 403, and unknown `Host` headers a 400. Plain clients like `curl` are unaffected.
