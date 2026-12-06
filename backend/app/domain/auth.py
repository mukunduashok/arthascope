"""Owner login: the 6-digit PIN, its brute-force throttle, and browser sessions.

A PIN is easy to guess offline, so it is only ever checked here, behind a throttle: after
`FREE_ATTEMPTS` wrong tries in a row the login locks for 30 s, doubling each further miss up to 1 h.
Passkeys (see `domain/passkeys.py`) bypass the throttle: they cannot be guessed.
Functions flush and never commit.
"""

import hashlib
import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import AuthCredential, AuthSession

PIN_PATTERN = re.compile(r"\d{6}")
FREE_ATTEMPTS = 5
MAX_LOCK = timedelta(hours=1)
SESSION_IDLE = timedelta(minutes=15)  # signed out after this long without a request
SESSION_TOUCH = timedelta(minutes=1)  # last-seen is refreshed at most this often (spares a write per request)
_CREDENTIAL_ID = 1
_SCRYPT = {"n": 2**14, "r": 8, "p": 1}


class LockedError(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__(f"Too many wrong PINs; try again in {retry_after} seconds")
        self.retry_after = retry_after


def is_valid_pin(pin: str) -> bool:
    return PIN_PATTERN.fullmatch(pin) is not None


def _hash_pin(pin: str, salt: bytes) -> bytes:
    return hashlib.scrypt(pin.encode(), salt=salt, dklen=32, **_SCRYPT)


def _credential(session: Session) -> AuthCredential | None:
    return session.get(AuthCredential, _CREDENTIAL_ID)


def is_setup(session: Session) -> bool:
    return _credential(session) is not None


def set_pin(session: Session, pin: str) -> None:
    """Set or replace the PIN, clear the throttle and sign every browser out."""
    if not is_valid_pin(pin):
        raise ValueError("The PIN must be exactly 6 digits")
    salt = secrets.token_bytes(16)
    pin_hash = f"scrypt${salt.hex()}${_hash_pin(pin, salt).hex()}"
    credential = _credential(session)
    if credential is None:
        session.add(AuthCredential(id=_CREDENTIAL_ID, pin_hash=pin_hash, failed_attempts=0))
    else:
        credential.pin_hash = pin_hash
        credential.failed_attempts = 0
        credential.locked_until = None
    session.execute(delete(AuthSession))
    session.flush()


def check_pin(session: Session, pin: str, *, now: datetime | None = None) -> bool:
    """Whether `pin` is right. Raises `LockedError` while throttled; a wrong PIN counts toward the lock."""
    now = now or datetime.now(UTC)
    credential = _credential(session)
    if credential is None:
        return False
    if credential.locked_until and credential.locked_until > now:
        raise LockedError(int((credential.locked_until - now).total_seconds()) + 1)
    _, salt, expected = credential.pin_hash.split("$")
    if hmac.compare_digest(_hash_pin(pin, bytes.fromhex(salt)), bytes.fromhex(expected)):
        credential.failed_attempts = 0
        credential.locked_until = None
        session.flush()
        return True
    credential.failed_attempts += 1
    over = credential.failed_attempts - FREE_ATTEMPTS
    if over >= 0:
        credential.locked_until = now + min(timedelta(seconds=30) * 2**over, MAX_LOCK)
    session.flush()
    return False


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(session: Session) -> str:
    """A new signed-in browser; returns the secret for its cookie."""
    token = secrets.token_urlsafe(32)
    session.add(AuthSession(token_hash=_digest(token)))
    session.flush()
    return token


def is_signed_in(session: Session, token: str | None, *, now: datetime | None = None) -> bool:
    if not token:
        return False
    now = now or datetime.now(UTC)
    row = session.scalar(select(AuthSession).where(AuthSession.token_hash == _digest(token)))
    if row is None:
        return False
    if now - row.last_seen_at > SESSION_IDLE:
        session.delete(row)
        session.flush()
        return False
    if now - row.last_seen_at > SESSION_TOUCH:
        row.last_seen_at = now
        session.flush()
    return True


def end_session(session: Session, token: str | None) -> None:
    if token:
        session.execute(delete(AuthSession).where(AuthSession.token_hash == _digest(token)))
        session.flush()


def end_other_sessions(session: Session, keep_token: str | None) -> None:
    keep = _digest(keep_token) if keep_token else ""
    session.execute(delete(AuthSession).where(AuthSession.token_hash != keep))
    session.flush()
