# Design 01 — Gmail ingestion

Status: **v3 — answers from review applied, ready for sign-off**
Scope: connect Gmail, fetch the right emails on a schedule, parse them straight away, keep only the parsed results.
Out of scope: the parsers themselves (bank, Wint, CAS, NPS) — each gets its own short design.

## 1. Goal

Turn finance-related emails into structured data automatically. Emails stay in Gmail; our database keeps only parsed results and a small, content-free record of what was processed.

## 2. What Gmail can and cannot give us

| Data | Arrives by email? | Notes |
|---|---|---|
| Bank alerts (debit, credit, UPI, card) | ✅ Yes | Already handled in financial-coach |
| FD / RD open, maturity | ✅ Mostly | Bank-specific |
| Wint Wealth, other bond apps | ✅ Yes | e.g. `receipts@wintwealth.com` |
| CDSL / NSDL CAS | ✅ Yes (PDF, monthly) | Password = PAN |
| CAMS / KFintech CAS | ✅ Yes (after you request it) | Password = what you set on the request |
| NPS statement | ⚠️ Maybe | Depends on your CRA; check inbox |
| PPF statement | ❌ Usually not | Manual entry / yearly upload |
| EPF passbook | ❌ No | Manual entry / yearly upload |

## 3. Flow

```
           (once)                          (every 30 min + "Sync now")
User ──► /api/gmail/connect ──► Google ──► /api/gmail/callback ──► store refresh token (encrypted)

worker, for each enabled source:
  Gmail search (since last sync) ──► new message ids (skip ids already processed)
  ──► batch fetch (50 at a time, in memory)
  ──► parser for that source ──► save parsed records + one processed_email row
  ──► email and attachments dropped from memory
```

- **No raw storage.** Email bodies and attachments are never written to the database. PDFs are parsed in memory (or a temp file deleted right after, if a library needs a file path).
- Fetch → parse → throw away is feasible because Gmail keeps the original. To re-parse (parser bug fix, new password), we **re-fetch by Gmail id**.
- No parser yet for a source → email marked `pending`, picked up when the parser ships.

## 4. Key decisions

| Topic | Decision | Why |
|---|---|---|
| Gmail library | `google-auth-oauthlib` (login) + `google-api-python-client` (API) | Official; token refresh, retries and batch requests built in. |
| Permission | `gmail.readonly` only | Least access. |
| Google app status | Deferred. "Testing" mode during development (reconnect weekly). | Decide before daily use (§9). |
| Redirect URI | Dev: `http://localhost:8000/api/gmail/callback`. Home server: `https://<host>.<tailnet>.ts.net/api/gmail/callback` | Google allows only `localhost` or HTTPS. |
| Login security | OAuth `state` + PKCE | Standard protection against forged callbacks. |
| Secrets at rest | Refresh token and PDF passwords encrypted in app with `cryptography` Fernet; key from env / Docker secret | Key never reaches the DB or its logs. |
| Token expired / revoked | Account → `needs_reconnect`; sync stops; UI shows **Reconnect** | User-fixable in one click. |
| Which emails | Sources in the DB, editable on the Data page; seeded with defaults (§5) | Add/disable senders without code changes. |
| Incremental sync | Query `after:<last_sync − 1 day>`; skip ids in `processed_email` | Overlap + unique id = no gaps, no duplicates. |
| First sync | **Last 7 days** (setting `initial_lookback_days`). Longer history with the "Backfill" action (Data page: 3 months to 2 years; `backfill_days` up to 3650 via the API). | Fast first run; history when we're ready. |
| Sync status | `GET /api/gmail/status` has `syncing` (the `GMAIL_JOBS` advisory lock is held, by the API or the worker); the Data page polls only while it is true | One sync takes seconds; the UI no longer polls on a fixed timer. |
| Storing emails | **No** | Light DB; content stays in Gmail. |
| Speed | List ids (500/page) → fetch in batches of 50 → parse | No per-email calls; within Gmail quota. |
| Errors | Retry 429/5xx with backoff (built in). Parse errors recorded per email; sync continues. | One bad email never blocks the rest. |
| Logging | Counts and message ids only — never bodies, names or amounts | Privacy. |

## 5. Email sources (configurable)

Stored in `email_source`, editable on the Data page. Defaults (from the financial-coach prototype, with HDFC and SBI senders):

| Source | Senders (editable) | Extra filter | Attachments | Parser |
|---|---|---|---|---|
| `bank_alerts` | `alerts@hdfcbank.bank.in`, `cbsalerts.sbi@alerts.sbi.bank.in`, `*@hdfcbank.net`, `*@sbicard.com`, `*@icici.bank.in`, `*@axisbank.com`, `*@kotak.com`, `*@yesbank.in`, `*@pnbindia.in`, `*@bankofbaroda.com`, `*@cityunionbank.org` | `debited OR credited OR …` | No | `bank_alert` |
| `wint_wealth` | `*@wintwealth.com` | – | No | `wint` |
| `amazon_pay` | `no-reply@amazonpay.in` | – | No | `amazon_pay` |
| `cdsl_cas` | `*@cdslstatement.com` | `has:attachment filename:pdf` | PDF | `cas` |
| `nsdl_cas` | `*@nsdl.co.in` | `has:attachment filename:pdf` | PDF | `cas` |
| `cams_cas` | `*@camsonline.com`, `*@kfintech.com` | `has:attachment filename:pdf -from:kcra@kfintech.com subject:"Consolidated Account Statement"` | PDF | `cas` |
| `nps` | to confirm | `has:attachment filename:pdf` | PDF | `nps` |

- A sender is either a full address or a whole domain (`*@domain`). Values are validated before going into a Gmail query.
- Parsers are code (fixed list); senders and filters are data.

## 6. PDF passwords

- Stored encrypted in `pdf_password`, several per source, one per label (e.g. `cdsl_cas` → each family member's PAN, `cams_cas` → CAMS password).
- Wrong or missing password → email marked `needs_password`; UI shows **"Password needed for CAMS CAS"**.
- User enters the new password → saved encrypted → those emails are re-fetched by id and parsed. No email content was stored meanwhile.

## 6a. Untrusted mail and documents

Gmail's `from:` search matches the unauthenticated From header, and the sender list is public, so anyone can send
mail that looks like a bank alert or a statement. Before a parser sees an email (`ingest/sender_auth.py`):

- The From address must be one the source lists (a full address or `*@domain`, exact domain).
- Gmail's own verdict must back it: the topmost `Authentication-Results` header, only if its server is
  `mx.google.com` (headers the sender wrote sit below it and are ignored), must show `dmarc=pass` for the From
  domain, or a passing DKIM (`header.d` / `header.i`) or SPF (`smtp.mailfrom`) result for the same or a parent /
  sub domain. The header is read as RFC 8601 tokens (nested comments, quoted strings and `\` escapes; a comment or
  string that is not closed makes the whole header count as malformed), so text inside a comment or quoted value
  can never start a new `dkim=pass` entry. Checked on 2026-12-04 against about 130 real alerts and statements: all pass (`dmarc=pass`).
- Otherwise the email is recorded as **`unverified`** with `error_code` `SenderNotAuthenticated` or
  `UnexpectedSender` and is not parsed. It shows under `GET /api/gmail/emails?status=unverified` and in the source
  counts on the Data page; a genuine statement can be uploaded there instead (uploads come from the owner and are
  not checked). Unverified emails are not retried.
- An attachment over 20 MB is recorded as `failed` (`AttachmentTooLarge`) without being parsed.
- PDFs are read in a child process (`pdfsandbox/worker.py`, started by `parsers/pdf.py`): no environment (so no
  database URL or encryption key), 1 GiB of address space, 60 s CPU, no file writes, a 60 s wall-clock timeout
  (then it is killed) and at most 200 pages. Failures are recorded as `failed` with `PdfTooManyPages`,
  `PdfTimeout` or `PdfWorkerFailed`. This contains crashes, hangs and memory bombs in PDFium and the PDF
  libraries and keeps secrets out of their reach; it is not a full sandbox (the child is the same user in the same
  container, so the container limits in `docker-compose.yml` still matter). The child keeps the container's
  network: cutting it off with `unshare` is refused by Docker's default seccomp profile (tried: `unshare(CLONE_NEWUSER |
  CLONE_NEWNET)` returns EPERM), and loosening seccomp would weaken the container more than it helps. Groww xlsx files (uploads only)
  are refused if they would unpack to over 200 MB.

## 7. Data model (Postgres)

```
gmail_account    id, email (unique), refresh_token_enc, status(active|needs_reconnect), connected_at,
                 owner_id (person whose mailbox it is; their bank accounts get this owner)
email_source     name (PK), senders text[], extra_query, parser, enabled          -- shared by all accounts
gmail_sync_state account_id + source (PK), last_synced_at, last_error             -- progress per account
pdf_password     id (PK), source (FK email_source), label, password_enc, updated_at   -- unique (source, label)
processed_email  account_id + gmail_id (PK), source, received_at,
                 status(parsed|failed|pending|needs_password|ignored|unverified),
                 parser_version, error_code, processed_at
```

**Multiple Gmail accounts** (migration `0003`): connect as many as you like; each has its own token
and sync progress. Gmail ids are unique only within a mailbox, hence the `(account_id, gmail_id)` key.
An expired token marks only that account `needs_reconnect`; the others keep syncing.

- `processed_email` holds no content — only what's needed to skip duplicates and know what to re-fetch.
- Parsed rows (transactions, holdings, …) keep `gmail_id` for traceability. Their tables come with the parser designs.

## 8. Code layout (backend)

```
backend/
  pyproject.toml                 # uv-managed
  app/
    core/config.py               # pydantic-settings: DB URL, Google client, encryption key, lookback
    core/crypto.py               # encrypt/decrypt helpers (Fernet); core/time.py: IST, today_ist()
    db/models/                   # SQLAlchemy 2 models by area (ledger, market, ingestion, ...); db/session.py
    db/locks.py                  # advisory locks; `is_held` tells the status endpoint a sync is running
    gmail/oauth.py               # connect URL, callback, credential loading/refresh
    gmail/client.py              # thin wrapper: search ids, batch-fetch messages
    gmail/sync.py                # sync_account() (incremental or backfill), reprocess()
    gmail/jobs.py                # run_sync / run_reprocess for every account, under the GMAIL_JOBS lock
    ingest/message.py            # FetchedEmail / Attachment: what a parser receives (never persisted)
    ingest/runner.py             # run one parser on one document -> status (sync and uploads share it)
    ingest/passwords.py          # stored PDF passwords (lookup, upsert)
    ingest/file_import.py        # an uploaded statement goes through the same parser as its email source
    parsers/__init__.py          # PARSERS = {"bank_alert": ..., "cas": ...}; each: (email) -> records
    api/gmail.py                 # /connect, /callback, /status, /sync (?backfill_days=), /accounts/{id} (DELETE) and /owner,
                                 # /emails (+ /retry, dismiss), /sources, /passwords (PUT by source, DELETE by id)
    api/imports.py               # statement and Groww uploads
    worker.py                    # APScheduler: Gmail sync every 30 min, prices daily
  migrations/                    # Alembic
  tests/
```

The whole backend layout is in [docs/README.md](../README.md).

- `sync.py` takes the Gmail client and parser map as arguments, so tests use fakes — no network, no real emails. Gmail is external, so isolating it is justified; nothing else is abstracted.
- A parser is a plain function; the map is a dict, not a plugin system.

Dependencies (via `uv add`): `fastapi`, `uvicorn`, `sqlalchemy`, `psycopg[binary]`, `alembic`, `pydantic-settings`, `google-auth-oauthlib`, `google-api-python-client`, `cryptography`, `apscheduler`. Dev: `pytest`, `ruff`, `mypy`.

## 9. Risks

| Risk | Mitigation |
|---|---|
| Bank changes sender address | Edit the source on the Data page |
| Bank changes email format (same sender) | Parse fails → "needs review" list with counts; fix parser, re-fetch by id |
| Refresh token expired / revoked | `needs_reconnect` + Reconnect button |
| CAS password changes | `needs_password` + re-enter prompt; auto re-parse |
| Email deleted from Gmail before a re-parse | Accepted; already-parsed data stays |
| Parsed data, token and passwords are still sensitive | Secrets encrypted in app; turn on disk encryption on the server (one switch); encrypt backups |
| Testing-mode 7-day token expiry / unverified-app warning | Deferred; switch to "In production" before daily use |

## 10. Tests

- `sync`: new ids parsed and recorded; known ids skipped; overlap window; disabled sources skipped; parser failure recorded and sync continues; no parser → `pending`; wrong password → `needs_password`; new password → re-fetch + parse; revoked token → `needs_reconnect`.
- `sources`: invalid sender rejected; query built correctly (full address and `*@domain`).
- `oauth`: bad `state` rejected; token stored encrypted.
- `crypto`: round-trip; wrong key fails.
- Fixtures: built from **masked** samples only.
