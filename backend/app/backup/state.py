"""What the backup feature remembers in `app_setting`: the Drive connection and the last outcomes."""

import base64
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from google.oauth2.credentials import Credentials
from sqlalchemy.orm import Session

from app.backup.drive import DRIVE_SCOPE
from app.core.config import Settings
from app.core.crypto import Cipher
from app.db.models import AppSetting
from app.gmail.oauth import TOKEN_URI

CONNECTION_KEY = "backup.drive"
STATUS_KEY = "backup.status"


@dataclass(frozen=True, slots=True)
class Connection:
    email: str
    token_enc: str  # the Drive refresh token, encrypted like the Gmail ones


@dataclass(slots=True)
class Status:
    last_attempt_at: str | None = None
    last_success_at: str | None = None
    last_error: str | None = None  # an exception name or a short phrase, never data
    kept: int = 0
    newest: str | None = None  # file name of the newest backup in Drive


def _get(session: Session, key: str) -> dict[str, Any] | None:
    row = session.get(AppSetting, key)
    return dict(row.value) if row is not None else None


def _put(session: Session, key: str, value: dict[str, Any]) -> None:
    row = session.get(AppSetting, key)
    if row is None:
        session.add(AppSetting(key=key, value=value))
    else:
        row.value = value
    session.flush()


def load_connection(session: Session) -> Connection | None:
    value = _get(session, CONNECTION_KEY)
    return Connection(value["email"], value["token_enc"]) if value else None


def save_connection(session: Session, cipher: Cipher, email: str, refresh_token: str) -> None:
    token_enc = base64.b64encode(cipher.encrypt(refresh_token)).decode()
    _put(session, CONNECTION_KEY, {"email": email, "token_enc": token_enc})


def clear_connection(session: Session) -> None:
    for key in (CONNECTION_KEY, STATUS_KEY):
        if (row := session.get(AppSetting, key)) is not None:
            session.delete(row)
    session.flush()


def credentials(connection: Connection, cipher: Cipher, settings: Settings) -> Credentials:
    return Credentials(
        token=None,
        refresh_token=cipher.decrypt(base64.b64decode(connection.token_enc)),
        token_uri=TOKEN_URI,
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret.get_secret_value(),
        scopes=[DRIVE_SCOPE],
    )


def load_status(session: Session) -> Status:
    return Status(**(_get(session, STATUS_KEY) or {}))


def save_status(session: Session, status: Status) -> None:
    _put(session, STATUS_KEY, asdict(status))


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
