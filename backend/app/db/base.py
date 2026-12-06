"""Shared column types and mixins for all models."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, Numeric, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def str_enum[E: StrEnum](enum: type[E]) -> Enum:
    """Enum stored as plain VARCHAR with no DB constraint: adding a value never needs a migration."""
    return Enum(
        enum,
        native_enum=False,
        create_constraint=False,
        length=32,
        values_callable=lambda e: [m.value for m in e],
    )


# Exact decimal types. Money in rupees (paise precision); units and prices need more digits.
MONEY = Numeric(18, 2)
UNITS = Numeric(24, 8)
PRICE = Numeric(20, 6)
PERCENT = Numeric(7, 4)


class Source(StrEnum):
    GMAIL = "gmail"
    FILE = "file"
    MANUAL = "manual"
    API = "api"
    SYSTEM = "system"


def source_of(source_ref: str) -> Source:
    """Rows from an uploaded file carry a `file:<sha256>` reference; everything else came from Gmail."""
    return Source.FILE if source_ref.startswith("file:") else Source.GMAIL


class TimestampsMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ProvenanceMixin:
    """Where a row came from. `source_ref` is a Gmail id, file sha256, or API reference."""

    source: Mapped[Source] = mapped_column(str_enum(Source), default=Source.MANUAL)
    source_ref: Mapped[str | None] = mapped_column(String(128))


class EditableMixin:
    """`locked`: user edited it, so parsers must not overwrite it.
    `deleted_at`: soft delete, so parsers must not add it again."""

    locked: Mapped[bool] = mapped_column(default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
