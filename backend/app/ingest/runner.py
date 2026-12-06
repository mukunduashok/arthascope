"""Run one parser on one document and turn the result into a status, for emails and uploaded files alike."""

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.db.models import EmailStatus
from app.ingest.message import MAX_ATTACHMENT_BYTES, FetchedEmail
from app.parsers import ParseContext, Parser, PasswordRequiredError

log = logging.getLogger(__name__)

_REASONS = {
    "UnknownTemplateError": "Looks like a transaction, but this layout isn't known yet. If it is a real "
    "transaction it needs a new template; otherwise dismiss it.",
    "ValueError": "A date or amount in this email couldn't be read.",
    "PasswordRequiredError": "Needs a PDF password.",
    "AttachmentTooLarge": "An attachment is larger than 20 MB, so it was not read.",
    "PdfTooManyPages": "The PDF has too many pages (over 200), so it was not read.",
    "PdfTimeout": "Reading the PDF took too long and was stopped.",
    "PdfWorkerFailed": "The PDF could not be read (it may be damaged).",
    "SenderNotAuthenticated": "Gmail could not verify that the bank sent this, so it was not read. If it is "
    "genuine, upload the statement on the Data page.",
    "UnexpectedSender": "The sender is not one this source lists, so the email was not read.",
}


def failure_reason(error_code: str | None) -> str:
    """What to tell the user about an email whose parser stopped with this exception type."""
    return _REASONS.get(error_code or "", f"The parser stopped with {error_code or 'an error'}.")


@dataclass(frozen=True, slots=True)
class ParseResult:
    status: EmailStatus
    error_code: str | None = None


def run_parser(session: Session, parser: Parser, document: FetchedEmail, ctx: ParseContext) -> ParseResult:
    """A failing parser rolls back only its own writes (nested transaction)."""
    if any(len(a.content) > MAX_ATTACHMENT_BYTES for a in document.attachments):
        return ParseResult(EmailStatus.FAILED, "AttachmentTooLarge")
    try:
        with session.begin_nested():
            found = parser.parse(document, ctx)
    except PasswordRequiredError:
        return ParseResult(EmailStatus.NEEDS_PASSWORD)
    except Exception as exc:
        # Only the exception type is stored/logged; messages may include personal data.
        log.warning("Parser failed on %s: %s", ctx.source_ref, type(exc).__name__)
        return ParseResult(EmailStatus.FAILED, type(exc).__name__)
    return ParseResult(EmailStatus.PARSED if found else EmailStatus.IGNORED)
