"""Restoring a backup from Drive onto a fresh install.

This module only finds, downloads and checks a backup and leaves the decrypted dump in `restore/incoming.dump`
of the shared backup folder. Applying it needs the database owner, which the API deliberately does not have:
the `restore` service (docker-compose.yml, `tools/restore-from-drive.sh`) does that.
"""

import os
import secrets
import time
from pathlib import Path

from google.oauth2.credentials import Credentials

from app.backup.drive import DriveStore, RemoteBackup
from app.core.crypto import Cipher, InvalidToken

SESSION_TTL_SECONDS = 600
DUMP_MAGIC = b"PGDMP"  # the start of every `pg_dump -Fc` file
INCOMING = Path("restore") / "incoming.dump"


class RestoreError(Exception):
    """The backup cannot be restored; the message is safe to show (it names no data)."""


class RestoreSessions:
    """Google sign-ins made on the first-run screen, in memory only (like pending logins in OAuthService)."""

    def __init__(self) -> None:
        self._credentials: dict[str, tuple[Credentials, float]] = {}

    def add(self, credentials: Credentials) -> str:
        now = time.monotonic()
        self._credentials = {k: v for k, v in self._credentials.items() if v[1] >= now}
        session_id = secrets.token_urlsafe(32)
        self._credentials[session_id] = (credentials, now + SESSION_TTL_SECONDS)
        return session_id

    def get(self, session_id: str) -> Credentials | None:
        found = self._credentials.get(session_id)
        return found[0] if found and found[1] >= time.monotonic() else None


def _number(revision: str) -> int | None:
    return int(revision) if revision.isdigit() else None


def check_schema(backup_schema: str, code_head: str) -> None:
    """A backup from a newer version of the app cannot be read by an older one."""
    backup_number, head_number = _number(backup_schema), _number(code_head)
    newer = (
        backup_number > head_number
        if backup_number is not None and head_number is not None
        else backup_schema != code_head
    )
    if newer:
        raise RestoreError("This backup was made by a newer version of ArthaScope. Update the app first.")


def prepare(store: DriveStore, cipher: Cipher, backup: RemoteBackup, directory: Path, code_head: str) -> None:
    check_schema(backup.schema, code_head)
    try:
        dump = cipher.decrypt_bytes(store.download(backup.id))
    except InvalidToken:
        raise RestoreError(
            "This backup cannot be decrypted: ARTHASCOPE_ENCRYPTION_KEY is not the one it was made with."
        ) from None
    if not dump.startswith(DUMP_MAGIC):
        raise RestoreError("The backup is not a database dump.")
    target = directory / INCOMING
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as out:
        out.write(dump)
    partial.replace(target)
