# Bug and improvement tracker

Open findings, and findings fixed in the current release-readiness review (kept, marked **Fixed**, until the
release). Everything reviewed earlier (BUG-001 to BUG-040: security, layering, performance, frontend structure,
CI, personal data in the repository) is fixed and has been removed from this file; the numbering is kept so
references in code and docs still make sense. Locations are relative to the repository root.

| Group | Bugs |
|---|---|
| Partly fixed (remaining work described) | 011, 021, 037 |
| Won't fix, by decision | 030 |
| Release readiness (2026-12-03), open | none |
| Release readiness (2026-12-03), fixed | 041 to 044, 046 to 053 |

## Partly fixed

### BUG-011: Full net-worth history rebuild performs repeated full calculations in a request

- **Area:** Backend performance and responsiveness
- **Status:** Fixed (2026-12-02), partly — rebuild runs in the background (202, one at a time). Batching position calculations is deferred until profiling shows it is needed.
- **Location:** `backend/app/analytics/networth.py` — `rebuild_history`;
  `backend/app/api/networth.py` — `/history/rebuild`
- **Problem:** The rebuild calculates positions separately for every weekly
  point. A full rebuild over a long history can issue many repeated full-data
  queries and run for a long time in the HTTP request.
- **Fix:** Run long rebuilds as background work and consider reusing or batching
  the data needed to calculate multiple dates if profiling confirms it is a
  bottleneck.

### BUG-021: Repeated code (DRY)

- **Area:** Backend maintainability
- **Status:** Fixed (2026-12-02), except the two PII maskers — `holdings.record_holding` and friends, one decimal and one date reader in `parsers/text.py`, shared close/dedupe helpers, `Settings.cipher`, `api/deps.py` (`SessionDep`, `SettingsDep`, `CipherDep`, `read_upload`, `get_or_404`). The two maskers stay separate: `tools/mask_samples.py` is a standalone, config-driven offline script with its own locked dependencies, while `scripts/inspect_emails.py` runs inside the API container against live mail; sharing code would couple the locked script to the app.
- **Location:** several; each item names its places
- **Problem:** The same thing is written several times, each copy a chance for drift:
  - `cas.py`: `upsert_snapshot(...)` ×7 and `insert_price(...)` ×6 with nine keyword arguments each.
  - `nps.py` `_import` re-implements the snapshot upsert and price insert inline and bypasses
    `domain/holdings.py`.
  - `broker_import.py`: `sign = 1 if side == "BUY" else -1` ×3; the "closed: not in the statement" `Item`
    built twice; `_close` duplicates `cas._close_unlisted`.
  - Hash-based `dedupe_key` row building in `cas._insert_transactions` and `nps._import`.
  - Number and date readers: `cas._amount`, `nps._num`, `parsers/text.money`, `cas._maybe_date`,
    `cas._to_date`, `text.day`.
  - `Cipher(settings.encryption_key.get_secret_value())` in four places (`api/gmail.py`, `api/spending.py`,
    `gmail/jobs.py`, `scripts/inspect_emails.py`).
  - `SessionDep`/`SettingsDep` declared in three routers; the upload-size check and constants
    (`MAX_UPLOAD_BYTES`, `MAX_STATEMENT_BYTES`) three times in `api/spending.py`; the "get or 404" pattern nine
    times.
  - Two separate PII-masking implementations (`tools/mask_samples.py` and `scripts/inspect_emails.py`).
- **Fix:** One helper per item: a `holdings.record_holding(...)` that does snapshot plus price (also used by
  `nps.py`), a `Settings.cipher` property or dependency, `api/deps.py`, a `read_upload(file, limit)` helper,
  one decimal/date reader in `parsers/text.py`. Do not add generic frameworks for this.

### BUG-037: Runtime checks written as `assert`; the health endpoint checks nothing

- **Area:** Error handling / observability
- **Status:** Fixed (2026-12-02), partly — input-dependent asserts are specific errors; `/api/health` runs `SELECT 1` and returns 503 when the database is down. The worker health signal was added with BUG-048 (2026-12-06); two internal-invariant asserts remain (`gmail/oauth.py` PKCE verifier, `ingest/message.py` parsed type).
- **Location:** `api/gmail.py` — `callback` (`assert creds.refresh_token is not None`); `gmail/jobs.py` — `_run`
  (`assert isinstance(engine, Engine)`); `domain/broker_import.py` — `_stock_instrument`, `_stock_holdings`
  (`assert inst is not None`, `assert f.as_of is not None`); `main.py` — `health`
- **Problem:** Asserts vanish under `python -O` and give a bare 500 with no message. `/api/health` always
  returns ok, even when the database is unreachable, and the worker has no health signal at all.
- **Fix:** Raise a specific error with a message where the condition can come from input. Have `health` run
  `SELECT 1` (a separate cheap `/api/health` for liveness is fine if the container check needs it).

## Won't fix

### BUG-030: Half of the data model has no code behind it (YAGNI)

- **Area:** Over-engineering / schema
- **Status:** Won't fix (2026-12-02) — the owner decided to keep the tables and `pgvector`: RAG, goals, budgets and rebalancing are planned (see `docs/design` and `STATUS.md`).
- **Location:** `backend/app/db/models/` and migration `0002_domain_model.py`: `Conversation`, `Message`,
  `Document`, `Chunk`, `UserFact`, `AgentRun`, `Insight`, `Notification`, `AppSetting`, `MerchantAlias`,
  `Tag`, `CashTransactionTag`, `FollowUp`, `ParseCorrection`, `InstrumentMetric`, `Goal`, `GoalLink`,
  `AllocationTarget`, `Budget`, `RecurringItem`
- **Problem:** 20 of 38 ORM models are not read or written anywhere in `app/` or `scripts/`. STATUS.md files
  the features that need them (AI/RAG, goals, rebalancing) under "Later phases". The guidelines say not to add
  structure for speculative requirements.
- **Cost:** The tables, the `pgvector` dependency (a special database image, `CREATE EXTENSION vector` in the
  migration and in `conftest.py`, the `pgvector` Python package) and the merge SQL entries for `goal_link` and
  `recurring_item` all exist for features that are not built. Each future feature will need its own design
  anyway, so the early guess is likely to change, and changing it later needs a data migration.
- **Fix:** Remove the unused models from the live schema and add them in the migration that ships each
  feature. If the database is already deployed, do it with a new migration that drops the empty tables, and
  drop the `vector` extension and image with the AI tables. Keep the design in `docs/design/02-data-model.md`.
  Backward-compat risk is low (no code reads them), but confirm the tables are empty first.

## Release readiness (2026-12-03)

Review for publishing the repository on GitHub and an image on GitHub Container Registry (ghcr.io). Checked: repository contents,
Dockerfile and the built image, `docker-compose.yml`, CI, the HTTP surface of the running app, dependencies
(`pip-audit` on the locked runtime dependencies and `npm audit`: no known vulnerabilities on 2026-12-03).
Personal data in the repository (BUG-040) was found and removed in the same review.

**Verdict.** The intended deployment is self-hosted on the owner's machine, with Docker Compose publishing the
API only on `127.0.0.1`. Downloading an image from a public registry does not expose the running app. The app
has its own login (PIN and passkeys, design 11); still keep the port on loopback and reach it remotely through
an access layer such as Tailscale Serve, never Funnel or a published port.
Publish an image after the remaining packaging, privacy, and container-hardening
gates below.

| Bug | Priority |
|---|---|
| 041, 042 to 044 (fixed), 046 (fixed), 047 (fixed) | Medium |
| 048 to 053 (049, 050 fixed) | Low |

### BUG-041: No reproducible build and publish pipeline for the image

- **Area:** Packaging
- **Status:** Fixed (2026-12-06), except that the release workflow has not run yet (it needs a pushed tag on GitHub). `.github/workflows/release.yml` builds amd64 + arm64 on `vX.Y.Z` tags, scans an amd64 build with Trivy first (fails on fixable HIGH / CRITICAL), then pushes `ghcr.io/<owner>/<repo>:X.Y.Z`, `:X.Y` and `:latest` with SBOM and provenance using `GITHUB_TOKEN` (ghcr.io instead of Docker Hub, as decided). The Dockerfile pins all three base images by digest, has OCI labels and `EXPOSE 8000`; compose names the image (`ARTHASCOPE_IMAGE`, `ARTHASCOPE_VERSION`); the README documents the build command. Checked locally: the documented `docker buildx build` works, and the same Trivy scan found 5 fixable HIGH findings in the first build (bundled pip's urllib3 and msgpack, setuptools, and Debian openssl / libzstd fixes newer than the base image). The image now upgrades Debian packages and removes pip, and the scan is clean. First release: allow Actions to write packages and make the package public.
- **Location:** `backend/Dockerfile`; `docker-compose.yml`; `.github/workflows/`
- **Problem:** Only `docker compose up --build` works: the Dockerfile needs the `frontend` build context
  (`--build-context frontend=./frontend`), which is undocumented outside the compose file. There is no `image:`
  name, tag scheme or version, no release workflow, and the image is built for the build host's architecture
  only (amd64 here; Apple-silicon and Raspberry Pi users would get an emulated or missing image). Base images
  (`node:22-slim`, `python:3.14-slim`, `ghcr.io/astral-sh/uv:0.11`) are pinned by tag, not digest, so a rebuild can
  change silently. No SBOM or provenance, no image scan.
- **Fix:** Add a release workflow on version tags: `docker/setup-buildx-action`, `docker/build-push-action` with
  `platforms: linux/amd64,linux/arm64`, `provenance` / `sbom` on, tags `X.Y.Z`, `X.Y` and `latest`, a Trivy scan
  that fails on HIGH / CRITICAL, login to ghcr.io with the workflow `GITHUB_TOKEN` (`packages: write`). Pin base
  images by digest (let Dependabot bump them). Add `image: ghcr.io/<owner>/arthascope:${ARTHASCOPE_VERSION:-latest}` next to
  `build:` in compose and document the build command. Add OCI labels (`org.opencontainers.image.source`,
  `licenses`, `version`) and `EXPOSE 8000`.

### BUG-042: API responses carry no cache or security headers

- **Area:** Security
- **Status:** Fixed (2026-12-06) — `core/headers.py` adds `Cache-Control: no-store`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer` to every `/api` response, refusals included (outermost middleware in `main.py`). Test in `tests/test_origin.py`; checked on the rebuilt stack.
- **Location:** `backend/app/web.py` (`SECURITY_HEADERS` apply to static files only); `backend/app/main.py`
- **Problem:** Verified on the running app: `GET /api/networth` returns no `Cache-Control`, `X-Content-Type-Options`
  or `Referrer-Policy`. A browser or proxy may keep financial JSON in its cache, and the headers that exist for the
  UI are missing on the data. (The service worker correctly skips `/api`.)
- **Fix:** One middleware that adds `Cache-Control: no-store`, `X-Content-Type-Options: nosniff` and
  `Referrer-Policy: no-referrer` to every `/api` response (and the CSP to the UI as now). Test it next to
  `test_origin.py`.

### BUG-043: The access log records OAuth codes and search text

- **Area:** Security / privacy
- **Status:** Fixed (2026-12-06) — `core/logs.py` (`HideQueryString`) drops the query string from uvicorn access-log lines. Test in `tests/test_units.py`; checked live: a `?q=` search no longer appears in the container log.
- **Location:** `backend/Dockerfile` (uvicorn default access log); `api/gmail.py` — `callback`
- **Problem:** uvicorn logs the full request line. `/api/gmail/callback?code=…&state=…` puts Google's
  authorisation code in the container log, and `/api/transactions?q=…` puts what the user searches for there. The
  code is single use and bound by PKCE, so this is low impact, but logs are routinely shared in bug reports.
- **Fix:** Run uvicorn with `--no-access-log` and log method, path (no query) and status from a small middleware,
  or filter the query string in a `logging.Filter` on `uvicorn.access`.

### BUG-044: The database URL is built from the password without escaping

- **Area:** Configuration
- **Status:** Fixed (2026-12-04) — `app/core/config.py` now builds the URL from `ARTHASCOPE_DB_HOST`, `_DB_USER`,
  `_DB_PASSWORD`, `_DB_NAME` and `_DB_PORT` with `URL.create`, which escapes the password; compose passes the parts
  (see BUG-047). `ARTHASCOPE_DATABASE_URL` still works for development and tests. A test covers `@`, `/`, `:`
  and `%` in the password; the README no longer says "any" password without qualification.
- **Location:** `docker-compose.yml` (`ARTHASCOPE_DATABASE_URL: postgresql+psycopg://arthascope:${POSTGRES_PASSWORD}@db…`);
  `README.md` ("Any strong password"); `.env.example`
- **Problem:** A password containing `@`, `/` or `:` produces a URL that parses to a different host (verified with
  SQLAlchemy's `make_url`: `p@ss/w:rd` gives host `ss`). The stack then fails to start with an error that does
  not mention the password. "Any strong password" is therefore wrong advice.
- **Fix:** Compose passes `POSTGRES_PASSWORD` separately and `app/core/config.py` builds the URL with
  `URL.create` (which escapes), or the README says to generate a hex or URL-safe password
  (`openssl rand -hex 24`) and `.env.example` shows it.

### BUG-046: Untrusted files are parsed with no isolation or limits

- **Area:** Security
- **Status:** Fixed (2026-12-04) — see design 01, section 6a. Gmail mail is parsed only if the From address is listed
  by the source and Gmail's own `Authentication-Results` shows DMARC, or an aligned DKIM / SPF, passing (new status
  `unverified`, never retried; genuine statements can be uploaded). PDFs are read in a child process
  (`app/pdfsandbox/worker.py`, started by `app/parsers/pdf.py`) with no environment, 1 GiB memory, 60 s CPU, no file
  writes, a 60 s timeout and a 200-page limit; attachments over 20 MB are recorded as `failed`; Groww xlsx files
  that unpack to over 200 MB are refused. The child shares the container's user, so it contains crashes, hangs and
  memory bombs and keeps secrets out of reach, but it is not a full sandbox.
- **Location:** `backend/app/parsers/cas*.py`, `nps.py`, `groww.py`; `gmail/sources.py`
- **Problem:** Email sources are selected by sender address (`from:*@bank.example`), and the sender of a message can
  be forged. Attachments (PDF through `casparser` / `pdfplumber`, xlsx through `openpyxl`) and uploads are parsed
  in the API / worker process with the database credentials and encryption key in reach. A crafted PDF or a zip
  bomb inside an xlsx could use up memory or time, and a parser flaw would run inside that process. Upload size is
  capped (20 MB) but attachment size, page count and parse time are not.
- **Fix:** Apply defense in depth: cap attachment size, PDF pages, and processing time; parse PDF / xlsx files in
  a resource-limited subprocess with no database credentials or encryption key; keep it unprivileged. For Gmail
  messages, use only a trusted Gmail-added `Authentication-Results` header and require at least one passing,
  sender-aligned DKIM or SPF result before parsing. Explicitly record skipped messages so the owner can
  investigate or upload a legitimate statement manually; never silently treat an unverified message as
  successfully imported.

### BUG-047: Containers hold more privilege and secrets than they need

- **Area:** Security / deployment
- **Status:** Fixed (2026-12-04) — `migrate` runs as the database owner and, after the migrations, creates the
  restricted role `arthascope_app` (`app/db/roles.py`: row access only, no DDL; password from the new
  `ARTHASCOPE_APP_DB_PASSWORD`). `api` and `worker` connect as that role. Compose has no `env_file`: each service
  gets only the variables it uses (`POSTGRES_PASSWORD` reaches only `db` and `migrate`). The app containers run
  `read_only` with a tmpfs `/tmp`, `cap_drop: ALL`, `no-new-privileges`, `mem_limit: 1g` and rotated `json-file`
  logs; the README tells users to `chmod 600 .env`. The worker still receives the Google client secret, because it
  needs it to refresh Gmail tokens. Existing installs must add `ARTHASCOPE_APP_DB_PASSWORD` to `.env`.
- **Location:** `docker-compose.yml`; `backend/Dockerfile`; `.env`
- **Problem:** (a) The `api` and `worker` containers connect as `arthascope`, the Postgres superuser (created by
  `POSTGRES_USER`), although only the migration needs to create the `vector` extension. (b) `env_file: .env` gives
  every container every secret, including `POSTGRES_PASSWORD` and the Google client secret, though the worker
  never serves OAuth and the API never needs the Postgres admin password. (c) No `read_only`, `cap_drop: [ALL]`,
  `security_opt: no-new-privileges`, memory / CPU limits or log rotation (the default `json-file` driver grows
  without bound). (d) `.env` is created world-readable (mode 644 in this checkout).
- **Fix:** Create a least-privilege application role in a migration or init script and give `api` / `worker`
  only its URL; pass each service only the variables it uses; add `read_only: true` (with a tmpfs for `/tmp`),
  `cap_drop`, `no-new-privileges`, `mem_limit`, and `logging: {driver: json-file, options: {max-size, max-file}}`;
  tell users to `chmod 600 .env`.

### BUG-048: No container health checks

- **Area:** Operations
- **Status:** Fixed (2026-12-06) — the image has a `HEALTHCHECK` that calls `/api/health` (database-aware) with the Python standard library; the worker reports through a heartbeat file the scheduler touches every minute (`app/core/heartbeat.py`), checked by `python -m app.core.heartbeat` (stale after 3 minutes) as the worker's compose health check; `migrate` has its check disabled. Test in `tests/test_units.py`; verified on the rebuilt stack: api and worker `healthy`, the worker check exits 1 without the file and 0 after the next beat. This also closes the worker part of BUG-037.
- **Location:** `backend/Dockerfile`; `docker-compose.yml`
- **Problem:** The image has no `HEALTHCHECK` (inspected) and compose has none for `api` or `worker`, although
  `/api/health` exists and checks the database. A hung API is not restarted; dependents cannot wait for it. The
  worker still has no health signal (see BUG-037).
- **Fix:** `HEALTHCHECK` calling `/api/health` with the Python standard library (no curl in the image); for the
  worker, a heartbeat file touched by each job, checked by a second command.

### BUG-049: OpenAPI and docs pages are public

- **Area:** Security
- **Status:** Fixed (2026-12-06) — `/docs`, `/redoc` and `/openapi.json` are served only with `ARTHASCOPE_ENABLE_DOCS=true` (default off; passed through compose). `npm run gen:api` is unaffected. Test in `tests/test_origin.py`; README, AGENTS.md and docs say how to turn it on.
- **Location:** `backend/app/main.py` (`FastAPI(...)` defaults)
- **Problem:** `/docs`, `/redoc` and `/openapi.json` are served (verified, 200). They describe every endpoint to
  anyone who can reach the port. Harmless on loopback, noise on a shared host.
- **Fix:** A setting `ARTHASCOPE_ENABLE_DOCS` (default off in the image, on in development) passed to `docs_url`,
  `redoc_url` and `openapi_url`. The frontend's `gen:api` script imports the schema directly and is unaffected.

### BUG-050: Error logs can contain transaction data

- **Area:** Privacy / observability
- **Status:** Fixed (2026-12-06) — the engine and Alembic use `hide_parameters=True`, and `core/logs.py` (`HideDatabaseErrorDetails`) replaces the database's own error message, which still quotes the failing value (the test shows this), with a placeholder in logs (app and uvicorn handlers). Test in `tests/test_units.py`.
- **Location:** `gmail/sync.py` (`log.exception("Sync failed …")`), `api/gmail.py`, `api/networth.py`, `worker.py`
- **Problem:** `log.exception` writes the traceback and the exception message. Database errors from SQLAlchemy
  include the failing statement's parameters, which here are amounts, descriptions and account numbers. The
  code takes care elsewhere to log counts and exception names only (`ingest/runner.py`).
- **Fix:** Log `type(exc).__name__` plus the traceback with `exc_info` limited to frames, or set
  `hide_parameters=True` on the engine so SQLAlchemy messages carry no values. The engine option is a one-line
  change in `db/session.py`.

### BUG-051: No backup, restore or upgrade guidance

- **Area:** Operations
- **Status:** Fixed (2026-12-06) — README "Backup, restore and upgrade" and `tools/backup.sh` (encrypted `pg_dump` through the `db` container, passphrase file must be `chmod 600`, newest 14 kept, restore only into a new database and removed again on failure). Tested on the live database: backup, restore into a scratch database with identical row counts, wrong passphrase and existing database refused. The key's role, "back up before upgrading", scheduling and retention are documented. The automatic Google Drive upload requested as a follow-up was built the same day (design 12, `docs/design/12-drive-backup.md`).
- **Location:** `README.md`; `docs/development.md`
- **Problem:** All state is in the `pgdata` volume plus `ARTHASCOPE_ENCRYPTION_KEY`. The README says to keep a copy of the
  key but not how to back up or restore the database, how to move to a new host, or how upgrades behave
  (`migrate` runs `alembic upgrade head` on every start, and downgrades are not tested against data). Losing the
  volume loses everything that came from statements that can no longer be fetched.
- **Fix:** Document `pg_dump` / restore, "back up before upgrading", and the key's role. Store an encrypted
  database dump in the owner's Google Drive, and keep the encryption/recovery key separately from the dump.
  Recommend a scheduled backup and a documented retention policy; do not broaden the app's Gmail OAuth access to
  Google Drive unless automatic uploads are deliberately chosen.

### BUG-052: CI and supply chain hygiene

- **Area:** Project setup
- **Status:** Fixed (2026-12-06) — `.github/workflows/ci.yml` references every Action by commit SHA (tag in a comment); a new `audit` job (also weekly) runs `pip-audit` on the exported lockfile (through `uvx`, so no dependency was added) and `npm audit --omit=dev`; `.github/dependabot.yml` covers uv, npm, Docker, Docker Compose and GitHub Actions weekly. Both audits were run locally on 2026-12-06: no known vulnerabilities. The image scan belongs to the release workflow (BUG-041).
- **Location:** `.github/workflows/ci.yml`
- **Problem:** Actions are referenced by tag (`actions/checkout@v4`), not commit SHA; there is no Dependabot or
  Renovate configuration for Python, npm, Docker base images or Actions; no vulnerability scan runs in CI (the
  audits in this review were run by hand: clean).
- **Fix:** Pin actions by SHA, add `.github/dependabot.yml` (pip / uv, npm, docker, github-actions), add `pip-audit`
  and `npm audit --omit=dev` steps and the image scan from BUG-041.

### BUG-053: Public-repository housekeeping

- **Area:** Project setup
- **Status:** Fixed (2026-12-06) — `CONTRIBUTING.md` (data-masking rule first, then points to `docs/development.md`, AGENTS.md and the checks), `.github/PULL_REQUEST_TEMPLATE.md`, issue forms for bugs and features / new templates (each with a "masked all personal data" confirmation; blank issues off), and a README link. No repository URL is baked in; the issue chooser has no security link because the repository name is not confirmed (SECURITY.md covers it).
- **Location:** repository root
- **Problem:** Missing before others can contribute or trust it: `CONTRIBUTING.md` (the rules are in `AGENTS.md`, which
  is written for coding agents), issue / PR templates, a note in the README that screenshots and sample data must
  be masked (the masking tool is in `tools/`).
- **Fix:** Add the files and point `CONTRIBUTING.md` at `docs/development.md`.

## Release validation (2026-12-06)

Scans run before publishing: gitleaks on the files that would be committed (no findings); search of those files for real
values taken from the live database and `.env` (names, emails, account identifiers, counterparties, UPI ids, secrets):
two real shop names in parser tests and the last digits of a real UPI id in a new example were replaced with synthetic
ones, nothing else; patterns for emails, PAN, phone, Aadhaar, IP and home paths (only synthetic values, plus the owner's
own contact in `SECURITY.md` and `pyproject.toml`); `pip-audit` and `npm audit` (0 vulnerabilities); Trivy on the built
image (HIGH / CRITICAL, fixable: none) and on the Dockerfile, compose file and workflows (none); actionlint (clean); an
independent security review of the Drive backup / restore, sender verification, PDF sandbox, headers and merchant rename
(no confirmed vulnerabilities).

Accepted residual risks (low, unconfirmed): `Authentication-Results` is split on `;` after removing `(...)` comments, so
text Gmail copied from a sender into a comment could in theory fake an entry (a real RFC 8601 tokenizer would remove the
doubt); the PDF child shares the container's volumes and network (it has no secrets and cannot write files); the api and
worker can write `/backups/restore/incoming.dump`, which the owner-level restore service applies only on a fresh install
and only when the owner runs it (a leftover dump is now deleted once a PIN exists).

Not done: the image could not be pushed to ghcr.io (the token in use is a fine-grained token without package access, and
the GitHub repository does not exist yet); the release workflow and CI have never run on GitHub.

## Suggested order

### Before publishing an image for other people to run

- ~~**BUG-047** — reduce container privileges and secret exposure.~~ **Fixed 2026-12-04.**
- ~~**BUG-046** — bound and isolate untrusted document parsing.~~ **Fixed 2026-12-04.**
- ~~**BUG-044** — make database URL construction safe for strong passwords.~~ **Fixed 2026-12-04.**
- ~~**BUG-050** — database errors in logs.~~ **Fixed 2026-12-06.**
- ~~**BUG-042** — no-store API responses.~~ **Fixed 2026-12-06.**
- ~~**BUG-043** — query strings in the access log.~~ **Fixed 2026-12-06.**
- ~~**BUG-049** — public API docs.~~ **Fixed 2026-12-06.**
- ~~**BUG-051** — backup, restore, upgrade guidance.~~ **Fixed 2026-12-06.**
- ~~**BUG-052** — CI and dependency hygiene.~~ **Fixed 2026-12-06.**
- ~~**BUG-041** — build and publish images (ghcr.io).~~ **Fixed 2026-12-06** (workflow not yet run on GitHub).
- ~~**BUG-048** — API and worker health checks.~~ **Fixed 2026-12-06.**
- ~~**BUG-053** — contributor guidance and templates.~~ **Fixed 2026-12-06.**

Nothing from this review is still open.

### Owner input needed

- **BUG-041:** decided 2026-12-04: publish to GitHub Container Registry, pushed from the release workflow with the
  built-in `GITHUB_TOKEN`. Implemented with tags `vX.Y.Z` → `X.Y.Z`, `X.Y`, `latest`; the owner name comes from the
  repository the workflow runs in. Still to confirm: that convention, and making the package public after the first push.
- **BUG-051 follow-up (Drive backup, built 2026-12-06):** decided one server with Drive as backup only; first-run
  restore offer; 7 daily + 4 weekly + 6 monthly; restore applied by a host command (keeps the BUG-047 privilege split).
  Still to do by the owner: enable the Drive API and register `…/api/backup/callback` as a redirect URI, connect Drive on
  the Data page, and try a real restore once. The Google sign-in and Drive calls could not be tried here (they need a
  browser sign-in), so the first real backup is the real test.

BUG-042, 046, 047 and 050 (all fixed) were the security/privacy gates for an image intended for general
self-hosting; BUG-041 is the publishing mechanism, not a reason to publish before those gates are met. The partly fixed items (BUG-011, BUG-021, BUG-037) can otherwise be handled as
capacity allows; BUG-011 waits for profiling.
