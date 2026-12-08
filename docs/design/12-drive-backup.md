# 12 · Backup to Google Drive and restore

## Goal and scope

One ArthaScope server, one database. A daily, encrypted, automatic copy of the whole database goes to the owner's
Google Drive, and a fresh install can offer to restore it. Devices (phone, laptop) are only browsers on the same
server, so there is nothing to merge between them. Running several separate instances that must converge is **not**
supported (it would need stable keys per row and conflict rules; see "Not covered").

## Decisions

| Decision | Why |
|---|---|
| Hidden `appDataFolder` (`drive.appdata` scope) | The app sees only its own files, in no visible folder. Files are visible only to the same OAuth client id. |
| A Drive connection separate from the Gmail accounts | No forced Gmail reconnect and no wider Gmail token. The sign-in suggests the first Gmail account (`login_hint`) but any Google account can hold the backups. Stored encrypted in `app_setting` (`backup.drive`). |
| Full `pg_dump -Fc`, encrypted with `ARTHASCOPE_ENCRYPTION_KEY` (Fernet) | One key to keep, already needed for the Gmail tokens and PDF passwords. No merge logic. Dump size is capped at 100 MB (held in memory). |
| `pg_dump` runs in a `backup` sidecar on the Postgres image | `pg_dump` must match the server version (19), which the app image does not carry. It connects as the restricted `arthascope_app` role (read access to every table), never as the owner. |
| The worker schedules and uploads; the sidecar only dumps on request | The worker asks once a day by creating `/backups/request` (or the owner presses "Back up now"); the sidecar leaves `pending/arthascope-<time>.dump`. All logic (due, back-off, retention) is Python and tested. |
| Keep 7 daily + 4 weekly + 6 monthly | One backup would be overwritten by tomorrow's bad state (a deleted account, a parser bug, a bad upgrade). About 17 files, a few MB. Windows count back from the newest backup, never the clock. |
| Restore is applied by a host command | The API runs as the restricted role and cannot replace tables (BUG-047). The dashboard finds, downloads and checks the backup; `tools/restore-from-drive.sh` applies it as the owner. |

## Flows

**Connect** (Data page → Backup to Google Drive → Connect): Google consent for `drive.appdata` plus the account's email;
the redirect is `/api/backup/callback` (register `…/api/backup/callback` as an extra redirect URI of the OAuth client and
enable the Drive API). Needs the owner's login.

**Daily cycle** (worker, every 5 minutes, only when connected):
1. A `dump-error` file left by the sidecar is recorded as `DumpFailed`.
2. If a dump is pending: encrypt, upload (name `arthascope-YYYYMMDD-HHMMSS.dump.enc`, properties: schema revision,
   SHA-256 of the plain dump), **download and decrypt it again and compare**, then delete the local dump, then prune.
   A failed upload keeps the dump and waits 15 minutes before retrying; a copy that cannot be read back is deleted from Drive.
3. Else, if no backup succeeded in 24 hours and none is already requested, ask the sidecar for one.

**Status** (`GET /api/backup/status`, Data page): account, last success, last error, files kept, newest, "backing up".
A warning shows when the last run failed or the last success is more than 2 days old (no warning before the first success) (for example after the 7-day Testing-mode
limit of Google tokens: "Connect Drive again").

**Restore on a fresh install** (first screen, only while no PIN is set):
1. "Restore from Google Drive" → Google sign-in (Drive scope, no refresh token kept; held in memory 10 minutes).
2. The dashboard lists the backups, newest first. Choosing one downloads it, decrypts it (wrong key → clear message),
   checks it is a dump and that it is not from a newer app version (`alembic_version`), and leaves it in
   `/backups/restore/incoming.dump` (mode 600).
3. The owner runs `tools/restore-from-drive.sh` (without a clone: the four `docker compose` commands in the README):
   stop `api`, `worker`, `backup`; `restore` service (it connects to
   Postgres as the database owner) first checks the file (a plain file written by the app user, starting `PGDMP`, readable by `pg_restore -l`;
   the API wrote it and the owner role applies it) and refuses if a PIN exists, then runs `pg_restore --clean --if-exists`;
   `migrate` upgrades an older schema and re-grants the application role; start everything. The old PIN works again.
   Residual risk: a compromised API on a fresh install could still plant a hostile dump; the worker deletes
   `incoming.dump` as soon as a PIN exists.
4. Skipping the offer and setting a PIN starts empty.

To roll back a live install: remove its data (`docker compose down -v`, which deletes the database volume) and use the
first-screen restore. There is deliberately no "restore over live data" button.

## What a new machine needs

The `.env` with the same `ARTHASCOPE_ENCRYPTION_KEY` and the **same Google client id and secret** (backups are visible
only to the client that wrote them; a new Google Cloud client cannot see old ones), the Drive API enabled and the extra
redirect URI registered, and a sign-in to the Google account that holds the backups. `POSTGRES_PASSWORD` and
`ARTHASCOPE_APP_DB_PASSWORD` can be new. After a restore: passkeys work only on the same host name; Gmail tokens are
restored but may have expired (Testing mode, 7 days), so reconnect Gmail if the Data page asks.

## Corner cases

- The backup account is disconnected or its access revoked: the status warns; the files stay in Drive.
- Switching to another Google account: old backups stay in the old Drive; new ones go to the new account.
- Dumps are consistent (`pg_dump` snapshot) while the app writes.
- The sidecar is down: the request waits; "Back up now" returns 503 if the shared folder cannot be written.
- The files are hidden from the Drive web page, so they cannot be downloaded by hand; the restore screen is the way in.
- Memory: the dump is held in memory three times (read, encrypted, read back), hence the 100 MB cap.
- Manual backups (`tools/backup.sh`, passphrase-encrypted) remain available and are independent of this.

## Not covered

Merging two live instances (device-1 and device-2 each with their own server). A browser or phone using the same server needs nothing.
If that is ever needed: stable keys per table (UUIDs), per-row last-writer-wins on `updated_at`, tombstones from
`deleted_at` (already there for most editable tables), and excluding settings, secrets and logins from the merge.

## Code

`backup/` (`drive.py` Drive client, `retention.py`, `job.py` cycle, `restore.py`, `state.py`, `schema.py`),
`api/backup.py`, `core/config.py` (`backup_dir`, `drive_redirect_uri`), `tools/backup-sidecar.sh`,
`tools/restore-apply.sh`, `tools/restore-from-drive.sh`, `tools/Dockerfile` (the tools image), `docker-compose.yml` (`backup`,
`restore`, volume `backups`),
frontend `features/data/DriveBackup.tsx`, `features/auth/RestoreFromDrive.tsx`.

## Tests

Retention windows, the cycle against a fake Drive (encrypted upload, read-back check, prune, failure back-off, dump
failure, corrupt read-back), restore preparation (wrong key, not a dump, newer version, file mode), who may call what
(restore only before a PIN, the shared Google return), status warnings. The automated tests use a fake Drive (real Google needs a
browser sign-in); the owner has run a real backup and a restore on a clean install. Checked on a scratch stack: sidecar dump as the application role, restore round trip, refusal when a
PIN exists.
