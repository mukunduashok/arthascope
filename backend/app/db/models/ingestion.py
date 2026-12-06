from datetime import datetime
from enum import StrEnum

from sqlalchemy import ARRAY, DateTime, ForeignKey, LargeBinary, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, str_enum
from app.db.enums import ImportedFileKind


class GmailAccountStatus(StrEnum):
    ACTIVE = "active"
    NEEDS_RECONNECT = "needs_reconnect"


class EmailStatus(StrEnum):
    PARSED = "parsed"
    FAILED = "failed"
    PENDING = "pending"  # no parser for this source yet
    NEEDS_PASSWORD = "needs_password"  # noqa: S105 - a status, not a secret
    IGNORED = "ignored"  # parser looked at it and found nothing relevant
    UNVERIFIED = "unverified"  # not parsed: the sender could not be verified (see ingest/sender_auth.py)


class GmailAccount(Base):
    __tablename__ = "gmail_account"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    refresh_token_enc: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(32), default=GmailAccountStatus.ACTIVE)
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Whose mailbox: bank accounts found only in this mailbox get this owner.
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("person.id", ondelete="SET NULL"))


class EmailSource(Base):
    __tablename__ = "email_source"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    senders: Mapped[list[str]] = mapped_column(ARRAY(String(320)))
    extra_query: Mapped[str] = mapped_column(String(500), default="")
    parser: Mapped[str] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(default=True)


class GmailSyncState(Base):
    """Sync progress of one source in one Gmail account."""

    __tablename__ = "gmail_sync_state"

    account_id: Mapped[int] = mapped_column(
        ForeignKey("gmail_account.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(ForeignKey("email_source.name", ondelete="CASCADE"), primary_key=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(200))


class PdfPassword(Base):
    """A password to try for a source's PDFs. Several per source, e.g. one PAN per family member."""

    __tablename__ = "pdf_password"
    __table_args__ = (UniqueConstraint("source", "label"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(ForeignKey("email_source.name", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(64))
    password_enc: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ProcessedEmail(Base):
    """One row per Gmail message we have handled. Holds no email content.
    Gmail ids are unique only within a mailbox, so the key includes the account."""

    __tablename__ = "processed_email"

    account_id: Mapped[int] = mapped_column(
        ForeignKey("gmail_account.id", ondelete="CASCADE"), primary_key=True
    )
    gmail_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    source: Mapped[str] = mapped_column(ForeignKey("email_source.name", ondelete="CASCADE"), index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), index=True)
    parser_version: Mapped[str | None] = mapped_column(String(32))
    # Exception class name only; messages may contain personal data.
    error_code: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ImportedFile(Base):
    """One row per uploaded file (PDF/CSV) we have handled. Holds no file content."""

    __tablename__ = "imported_file"

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[ImportedFileKind] = mapped_column(str_enum(ImportedFileKind))
    status: Mapped[str] = mapped_column(String(32))  # same values as EmailStatus
    parser_version: Mapped[str | None] = mapped_column(String(32))
    error_code: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
