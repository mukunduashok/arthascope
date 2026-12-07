"""In-memory representation of one fetched email. Never persisted."""

import base64
import email
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email import policy
from email.headerregistry import Address
from email.message import EmailMessage

_GMAIL_SERVER = "mx.google.com"
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024  # larger ones are not parsed


@dataclass(frozen=True, slots=True)
class Attachment:
    filename: str
    mime_type: str
    content: bytes


@dataclass(frozen=True, slots=True)
class FetchedEmail:
    gmail_id: str
    received_at: datetime
    sender: str
    subject: str
    text: str
    html: str
    attachments: list[Attachment] = field(default_factory=list)
    sender_address: str = ""  # the From address alone; empty if absent or not exactly one
    # What Gmail verified on arrival: the value of the topmost Authentication-Results header, if it is Gmail's
    # (`mx.google.com; dkim=pass ...`). Headers the sender wrote sit below it and are never read.
    auth_results: str = ""

    @classmethod
    def from_gmail(cls, message: dict[str, str]) -> FetchedEmail:
        """Build from a Gmail API `messages.get(format="raw")` response."""
        raw = base64.urlsafe_b64decode(message["raw"])
        mime = email.message_from_bytes(raw, policy=policy.default)
        if not isinstance(mime, EmailMessage):
            raise ValueError("The raw message is not an email message")
        text = html = ""
        attachments: list[Attachment] = []
        for part in mime.walk():
            if part.is_multipart():
                continue
            filename = part.get_filename()
            ctype = part.get_content_type()
            if filename:
                payload = part.get_payload(decode=True)
                if isinstance(payload, bytes):
                    attachments.append(Attachment(filename, ctype, payload))
            elif ctype == "text/plain" and not text:
                text = str(part.get_content())
            elif ctype == "text/html" and not html:
                html = str(part.get_content())
        return cls(
            gmail_id=message["id"],
            # internalDate is when Gmail received it (ms since epoch); more reliable than the Date header.
            received_at=datetime.fromtimestamp(int(message["internalDate"]) / 1000, tz=UTC),
            sender=str(mime.get("From", "")),
            subject=str(mime.get("Subject", "")),
            text=text,
            html=html,
            attachments=attachments,
            sender_address=_sender_address(mime),
            auth_results=_gmail_auth_results(mime),
        )


def _sender_address(mime: EmailMessage) -> str:
    addresses: tuple[Address, ...] = getattr(mime["From"], "addresses", ())
    return str(addresses[0].addr_spec).lower() if len(addresses) == 1 else ""


def _gmail_auth_results(mime: EmailMessage) -> str:
    topmost = str(next(iter(mime.get_all("Authentication-Results", [])), ""))
    return topmost if topmost.split(";")[0].strip().lower() == _GMAIL_SERVER else ""
