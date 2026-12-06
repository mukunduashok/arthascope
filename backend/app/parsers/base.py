"""Types shared by all parsers."""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.crypto import Cipher
from app.db.base import source_of as source_of
from app.ingest.message import FetchedEmail


class PasswordRequiredError(Exception):
    """No stored password opens the PDF; the user must add one."""


@dataclass(frozen=True, slots=True)
class ParseContext:
    session: Session  # write records here; same transaction as the processed_email row
    passwords: list[str]  # candidate PDF passwords for this source
    source_ref: str  # opaque trace string stored on every record; never parse it (use `mailbox_id`)
    cipher: Cipher  # for fingerprints (e.g. PAN) — never store the raw value
    mailbox_id: int | None = None  # the Gmail account the email came from; None for uploaded files


# Returns True if the email held relevant data, False if it should be marked `ignored`.
ParseFn = Callable[[FetchedEmail, ParseContext], bool]


@dataclass(frozen=True, slots=True)
class Parser:
    version: str
    parse: ParseFn
