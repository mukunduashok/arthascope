"""Backups in the hidden `appDataFolder` of a Google Drive: only this app (this OAuth client) can see them."""

import hashlib
import io
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload

DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.appdata"
EMAIL_SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email"]
SCOPES = [DRIVE_SCOPE, *EMAIL_SCOPES]
NAME_PREFIX = "arthascope-"
_NAME_RE = re.compile(r"^arthascope-(\d{8}-\d{6})\.dump\.enc$")
NUM_RETRIES = 3


@dataclass(frozen=True, slots=True)
class RemoteBackup:
    id: str
    name: str
    created: datetime
    size: int
    schema: str  # the Alembic revision the dump was taken at, e.g. "0010"


class DriveStore(Protocol):
    def list_backups(self) -> list[RemoteBackup]: ...

    def upload(self, name: str, data: bytes, *, schema: str, plain_sha256: str) -> RemoteBackup: ...

    def download(self, backup_id: str) -> bytes: ...

    def delete(self, backup_id: str) -> None: ...


def account_email(credentials: Credentials) -> str:
    """The Google account a sign-in belongs to (needs the `userinfo.email` scope)."""
    response = AuthorizedSession(credentials).get(
        "https://openidconnect.googleapis.com/v1/userinfo", timeout=10
    )
    response.raise_for_status()
    return str(response.json()["email"])


def backup_name(created: datetime) -> str:
    return f"{NAME_PREFIX}{created.astimezone(UTC):%Y%m%d-%H%M%S}.dump.enc"


def created_from_name(name: str) -> datetime | None:
    match = _NAME_RE.match(name)
    return datetime.strptime(match.group(1), "%Y%m%d-%H%M%S").replace(tzinfo=UTC) if match else None


class GoogleDriveStore:
    def __init__(self, credentials: Credentials) -> None:
        self._files = build("drive", "v3", credentials=credentials, cache_discovery=False).files()

    def list_backups(self) -> list[RemoteBackup]:
        found: list[RemoteBackup] = []
        page_token: str | None = None
        while True:
            response = self._files.list(
                spaces="appDataFolder",
                q=f"name contains '{NAME_PREFIX}'",
                fields="nextPageToken, files(id, name, size, appProperties)",
                pageSize=100,
                pageToken=page_token,
            ).execute(num_retries=NUM_RETRIES)
            for item in response.get("files", []):
                if backup := _backup_from(item):
                    found.append(backup)
            page_token = response.get("nextPageToken")
            if not page_token:
                return found

    def upload(self, name: str, data: bytes, *, schema: str, plain_sha256: str) -> RemoteBackup:
        media = MediaIoBaseUpload(io.BytesIO(data), mimetype="application/octet-stream", resumable=True)
        item = self._files.create(
            body={
                "name": name,
                "parents": ["appDataFolder"],
                "appProperties": {"schema": schema, "plain_sha256": plain_sha256, "format": "fernet-1"},
            },
            media_body=media,
            fields="id, name, size, md5Checksum, appProperties",
        ).execute(num_retries=NUM_RETRIES)
        if int(item["size"]) != len(data) or item.get("md5Checksum") != hashlib.md5(data).hexdigest():  # noqa: S324 - Drive's own checksum
            self.delete(item["id"])
            raise ValueError("Drive stored a different file than the one uploaded")
        backup = _backup_from(item)
        if backup is None:
            raise ValueError("Drive returned a backup with an unexpected name")
        return backup

    def download(self, backup_id: str) -> bytes:
        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(buffer, self._files.get_media(fileId=backup_id))
        done = False
        while not done:
            _, done = downloader.next_chunk(num_retries=NUM_RETRIES)
        return buffer.getvalue()

    def delete(self, backup_id: str) -> None:
        self._files.delete(fileId=backup_id).execute(num_retries=NUM_RETRIES)


def _backup_from(item: dict[str, Any]) -> RemoteBackup | None:
    created = created_from_name(item["name"])
    if created is None:
        return None
    return RemoteBackup(
        id=item["id"],
        name=item["name"],
        created=created,
        size=int(item.get("size", 0)),
        schema=str(item.get("appProperties", {}).get("schema", "")),
    )
