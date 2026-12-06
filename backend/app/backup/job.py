"""The worker's backup cycle, run every few minutes.

The `backup` sidecar (docker-compose.yml) owns `pg_dump`: it dumps when asked, by a `request` file, and leaves
the dump in `pending/`. This cycle asks once a day (or when the owner pressed "Back up now"), then encrypts a
pending dump with the app key, uploads it to Drive, checks it by downloading and decrypting it again, and only
then removes it locally and prunes old backups (retention.py). A failure leaves the dump for the next cycle.
"""

import hashlib
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from sqlalchemy.orm import Session, sessionmaker

from app.backup import state
from app.backup.drive import DriveStore, GoogleDriveStore, backup_name
from app.backup.restore import INCOMING
from app.backup.retention import to_delete
from app.backup.schema import database_revision
from app.core.config import Settings
from app.core.crypto import Cipher, InvalidToken
from app.domain import auth

log = logging.getLogger(__name__)

DUE_AFTER = timedelta(hours=24)
RETRY_AFTER = timedelta(minutes=15)
MAX_DUMP_BYTES = 100 * 1024 * 1024  # the whole dump is held in memory while it is encrypted
PENDING, REQUEST, DUMP_ERROR = "pending", "request", "dump-error"

type StoreFactory = Callable[[Credentials], DriveStore]


class BackupTooLarge(Exception):
    pass


class BackupNotRestorable(Exception):
    pass


def run_cycle(
    session_factory: sessionmaker[Session],
    settings: Settings,
    *,
    store_factory: StoreFactory = GoogleDriveStore,
    now: datetime | None = None,
) -> None:
    now = now or datetime.now(UTC)
    with session_factory() as session:
        if auth.is_setup(session):
            # Restore is only possible on a fresh install: a decrypted dump left from a skipped offer must go.
            (settings.backup_dir / INCOMING).unlink(missing_ok=True)
        connection = state.load_connection(session)
        if connection is None:
            return
        status = state.load_status(session)
        try:
            _cycle(session, settings, connection, status, store_factory, now)
        except RefreshError:
            session.rollback()
            status.last_error = "DriveAccessExpired"  # the owner has to connect Drive again
        except Exception as exc:
            session.rollback()  # a database error leaves the transaction unusable
            # Only the exception name is kept: messages can quote what was being handled.
            log.warning("Backup failed: %s", type(exc).__name__)
            status.last_error = type(exc).__name__
        state.save_status(session, status)
        session.commit()


def _cycle(
    session: Session,
    settings: Settings,
    connection: state.Connection,
    status: state.Status,
    store_factory: StoreFactory,
    now: datetime,
) -> None:
    directory = settings.backup_dir
    if (failure := directory / DUMP_ERROR).exists():
        failure.unlink()
        status.last_error, status.last_attempt_at = "DumpFailed", now.isoformat(timespec="seconds")
    pending = sorted((directory / PENDING).glob("*.dump"))
    if pending:
        if _backing_off(status, now):
            return
        for stale in pending[:-1]:
            stale.unlink()  # only the newest dump is worth uploading
        status.last_attempt_at = now.isoformat(timespec="seconds")
        store = store_factory(state.credentials(connection, settings.cipher, settings))
        _upload(session, settings.cipher, store, pending[-1], status, now)
    elif _is_due(status, now) and not (directory / REQUEST).exists():
        (directory / REQUEST).touch()


def _is_due(status: state.Status, now: datetime) -> bool:
    if (
        status.last_success_at is not None
        and now - datetime.fromisoformat(status.last_success_at) < DUE_AFTER
    ):
        return False
    return not _backing_off(status, now)


def _backing_off(status: state.Status, now: datetime) -> bool:
    return (
        status.last_error is not None
        and status.last_attempt_at is not None
        and now - datetime.fromisoformat(status.last_attempt_at) < RETRY_AFTER
    )


def _upload(
    session: Session, cipher: Cipher, store: DriveStore, dump: Path, status: state.Status, now: datetime
) -> None:
    if dump.stat().st_size > MAX_DUMP_BYTES:
        dump.unlink()
        raise BackupTooLarge
    data = dump.read_bytes()
    plain_sha256 = hashlib.sha256(data).hexdigest()
    created = datetime.fromtimestamp(dump.stat().st_mtime, UTC)
    remote = store.upload(
        backup_name(created),
        cipher.encrypt_bytes(data),
        schema=database_revision(session),
        plain_sha256=plain_sha256,
    )
    # A backup nobody has read back is only a hope: fetch it, decrypt it, compare.
    try:
        readable = hashlib.sha256(cipher.decrypt_bytes(store.download(remote.id))).hexdigest() == plain_sha256
    except InvalidToken:
        readable = False
    if not readable:
        store.delete(remote.id)
        raise BackupNotRestorable
    dump.unlink()
    remaining = store.list_backups()
    expired = set(to_delete([(b.id, b.created) for b in remaining]))
    for old_id in expired:
        store.delete(old_id)
    kept = [b for b in remaining if b.id not in expired]
    status.last_success_at, status.last_error = now.isoformat(timespec="seconds"), None
    status.kept, status.newest = len(kept), max(kept, key=lambda b: b.created).name
