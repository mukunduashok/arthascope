# Developing ArthaScope

Short version of the commands; rules for code are in [AGENTS.md](../AGENTS.md) and
[engineering_guidelines.txt](../engineering_guidelines.txt). What each area does: [README.md](README.md).

## Run

`docker compose up -d --build` from the repo root (it also reads `docker-compose.override.yml`, which builds the images
from the source instead of pulling the published ones; `docker compose -f docker-compose.yml …` skips it) starts `db` (Postgres 19 + pgvector), `migrate` (runs
`alembic upgrade head` and `python -m app.db.roles` as the database owner, then exits), `api` (port 8000, serves the built dashboard) and `worker` (Gmail sync every
30 minutes, prices at 21:30 IST). `.env` (user-owned, mode 600, never printed or committed) holds the passwords and
Google credentials; see the [README](../README.md#run-with-docker-compose) for the variables. Compose reads it only
to fill each service's `environment:` (no `env_file`): the owner password `POSTGRES_PASSWORD` reaches `db` and
`migrate`; `api` and `worker` get `ARTHASCOPE_APP_DB_PASSWORD` as the password of the restricted role
`arthascope_app` (`app/db/roles.py`: row access only, no DDL), and run read-only, without capabilities, with
`no-new-privileges`, a 1 GB memory limit and rotated logs. `api` and `worker` have health checks (`docker compose ps`): the API calls `/api/health`, the worker's scheduler touches a heartbeat file every minute (`app/core/heartbeat.py`).

After a code change rebuild only what changed: `docker compose up -d --build api` (or `worker`). A new migration
needs `docker compose up -d --build` so `migrate` runs. The `api` container bakes in the built frontend.

Settings (`ARTHASCOPE_` prefix, `backend/app/core/config.py`): `ENCRYPTION_KEY` and either `DATABASE_URL` or `DB_HOST` with `DB_USER`, `DB_PASSWORD`, `DB_NAME`, `DB_PORT` (the URL
is built with the password escaped), `APP_DB_PASSWORD` (read only by `app.db.roles`), empty values count as unset,
`GOOGLE_CLIENT_ID` / `_SECRET` / `_REDIRECT_URI`, `ALLOWED_HOSTS`, `INITIAL_LOOKBACK_DAYS` (default 7: a newly
connected account's first sync), `SYNC_INTERVAL_MINUTES` (30), `LOG_LEVEL`, `ENABLE_DOCS` (default off: `/docs`, `/redoc`, `/openapi.json`), `WEB_DIR`.

## Releasing

Push a tag `vX.Y.Z`: `.github/workflows/release.yml` builds amd64 + arm64, scans (fails on fixable HIGH / CRITICAL),
and pushes `ghcr.io/<owner>/<repo>:X.Y.Z`, `:X.Y`, `:latest` with SBOM and provenance, and the same for
`<repo>-tools` (built from `tools/`). A last job creates the GitHub release with `docker-compose.yml` attached, its
default `ARTHASCOPE_VERSION` replaced by the tag. The first run needs the repository's Actions to have write access
to packages; make both packages public once to let others pull them. Base images in `backend/Dockerfile` and
`tools/Dockerfile` are pinned by digest; Dependabot raises the updates. Try a release with a prerelease tag first
(`v0.1.1-rc1`: no `latest`, marked as a prerelease).

## Drive backup

Design 12. `docker compose` starts a `backup` service (the Postgres image, for a matching `pg_dump`) that dumps when the
worker asks; the worker encrypts, uploads, verifies and prunes (`backup/job.py`). `restore` is a one-off service
(`profile tools`) driven by `tools/restore-from-drive.sh`. Both run the tools image (`tools/Dockerfile`: the Postgres image
plus `backup-sidecar.sh` and `restore-apply.sh`), so a release needs no files beside `docker-compose.yml`; after
editing a script rebuild it with `docker compose up -d --build backup`. CI checks that `docker-compose.yml` alone is valid
and has no `build:` or host mounts. Needs the Drive API enabled and `…/api/backup/callback`
registered as a redirect URI. Test with a fake Drive (`tests/test_drive_backup.py`); real Google needs a browser sign-in.

## Backup and restore

`tools/backup.sh backup|restore` (see the [README](../README.md#backup-restore-and-upgrade)) writes and reads an
encrypted `pg_dump` through the `db` container. Take a backup before every upgrade: `migrate` upgrades the data in
place on start and downgrades are not supported on real data. The encryption key is not in the dump.

## Test database

Tests need PostgreSQL, never SQLite or mocks. With `arthascope-db-1` running:

```bash
docker exec arthascope-db-1 psql -U arthascope -d arthascope -c "CREATE DATABASE arthascope_test"   # once
export ARTHASCOPE_TEST_DATABASE_URL='postgresql+psycopg://arthascope:<POSTGRES_PASSWORD>@localhost:5432/arthascope_test'
export ARTHASCOPE_DATABASE_URL="$ARTHASCOPE_TEST_DATABASE_URL"
```

`<POSTGRES_PASSWORD>` comes from `.env`; URL-encode it if it has special characters. A run with skipped tests
is not a pass. Tests use synthetic data only and never contact Google.

## Checks

```bash
cd backend  && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests && uv run pytest -q -rs
cd frontend && npm run check && npm test
```

CI ([.github/workflows/ci.yml](../.github/workflows/ci.yml)) runs the backend ones against a PostgreSQL service.

## Adding things

- **Endpoint:** logic in `domain/` or `analytics/` (flush, never commit); the handler in `api/` maps and commits
  once; plain `def` for blocking work; add tests in `backend/tests/test_dashboard_api.py` (or the matching file);
  then `cd frontend && npm run gen:api` and commit `src/api/schema.ts`.
- **Column or table:** change the model in `db/models/`, add `backend/migrations/versions/00NN_*.py` (the
  migration test compares models with migrations and runs the downgrade), update [design 02](design/02-data-model.md).
- **Page:** `frontend/src/features/<name>/`, hooks in `api/queries/`, a route in `App.tsx`, an entry in
  `components/layout/nav.ts` (the first four show as phone tabs, the rest under "More"), then design 09.
- **Parser or email source:** parsers read documents only; register it in `parsers/__init__.py`; seed or edit the
  source row (migration or Data page); design 01 and the parser's own doc.
- **Docs:** update the design doc for the area, and the table in
  [README.md](README.md) if you add a doc, router or page.

## Checking a change live

Rebuild the container, then use the API (`curl`, with `-H 'Origin: http://localhost:8000'` on writes, after
`POST /api/auth/login` with `-c jar -b jar`) and the
dashboard at <http://localhost:8000>. Amounts start hidden: press *Show amounts*. Undo any test data you create
in the live database (it may hold real financial data).

## Upgrading from the Finass name

The project was renamed from Finass to ArthaScope. An install made before the rename needs:

- `.env`: rename every `FINASS_*` key to `ARTHASCOPE_*` (values unchanged; `POSTGRES_PASSWORD` stays).
- The Compose project, database user and database are now `arthascope`, so the data lives in a new volume
  (`arthascope_pgdata`). Move it with `pg_dump -Fc --no-owner --no-acl` from the old database and `pg_restore`
  into the new one, then check that the table row counts match before deleting the old `finass_pgdata` volume.
- Browsers forget the saved profile and theme once (the local-storage keys changed); pick them again.
- `ARTHASCOPE_ENCRYPTION_KEY` keeps its value, and the internal `finass-fingerprint:` salt in
  `backend/app/core/crypto.py` must not change, or stored fingerprints stop matching.
