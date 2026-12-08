"""Accounts and the cash ledger (spending, income, transfers)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    MONEY,
    Base,
    EditableMixin,
    ProvenanceMixin,
    Source,
    TimestampsMixin,
    str_enum,
)
from app.db.enums import (
    AccountKind,
    CategoryKind,
    CategorySource,
    FollowUpStatus,
    PaymentMethod,
)


class Account(TimestampsMixin, Base):
    """Anything owned or owed: bank, card, loan, demat, MF folio, NPS, EPF, PPF, FD, property..."""

    __tablename__ = "account"
    __table_args__ = (UniqueConstraint("kind", "institution_id", "identifier"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("person.id", ondelete="SET NULL"), index=True)
    institution_id: Mapped[int | None] = mapped_column(ForeignKey("institution.id", ondelete="SET NULL"))
    kind: Mapped[AccountKind] = mapped_column(str_enum(AccountKind))
    name: Mapped[str] = mapped_column(String(200))
    nickname: Mapped[str | None] = mapped_column(String(60))  # the user's own name for it; shown when set
    # Folio no., DP+client id, PRAN, UAN, or account last digits. Never a full card number.
    identifier: Mapped[str | None] = mapped_column(String(64))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    opened_on: Mapped[date | None] = mapped_column(Date)
    closed_on: Mapped[date | None] = mapped_column(Date)  # null = active
    # Kind-specific fields (IFSC, card billing day, loan terms, policy terms...), validated in code.
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)

    @property
    def display_name(self) -> str:
        return self.nickname or self.name


class BalanceSnapshot(Base):
    """Balance of a cash-like account (bank, card, wallet, loan) at a point in time."""

    __tablename__ = "balance_snapshot"
    __table_args__ = (UniqueConstraint("account_id", "as_of", "source"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"))
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    balance: Mapped[Decimal] = mapped_column(MONEY)  # loans and card dues are negative
    source: Mapped[Source] = mapped_column(str_enum(Source), default=Source.MANUAL)
    source_ref: Mapped[str | None] = mapped_column(String(128))


class Category(TimestampsMixin, Base):
    __tablename__ = "category"
    __table_args__ = (UniqueConstraint("parent_id", "name", postgresql_nulls_not_distinct=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("category.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[CategoryKind] = mapped_column(str_enum(CategoryKind))
    is_default: Mapped[bool] = mapped_column(default=False)


class Merchant(TimestampsMixin, Base):
    __tablename__ = "merchant"

    id: Mapped[int] = mapped_column(primary_key=True)
    merchant_key: Mapped[str] = mapped_column(String(200), unique=True)  # normalised name
    display_name: Mapped[str] = mapped_column(String(200))
    upi_id: Mapped[str | None] = mapped_column(String(200), unique=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("category.id", ondelete="SET NULL"))
    # The remembered category applies to transactions on or after this date; None means all of them.
    category_from: Mapped[date | None] = mapped_column(Date)


class MerchantAlias(Base):
    """Raw names / UPI ids seen in transactions that map to one merchant."""

    __tablename__ = "merchant_alias"

    id: Mapped[int] = mapped_column(primary_key=True)
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchant.id", ondelete="CASCADE"), index=True)
    alias_norm: Mapped[str] = mapped_column(String(200), unique=True)


class Tag(Base):
    __tablename__ = "tag"
    __table_args__ = (Index("uq_tag_name_lower", func.lower(text("name")), unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))


class CashTransaction(TimestampsMixin, ProvenanceMixin, EditableMixin, Base):
    """Money in (amount > 0) or out (amount < 0) of a cash-like account."""

    __tablename__ = "cash_transaction"
    __table_args__ = (
        UniqueConstraint("account_id", "dedupe_key"),
        Index("ix_cash_transaction_account_date", "account_id", "occurred_on"),
        Index("ix_cash_transaction_date", "occurred_on"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id", ondelete="RESTRICT"))
    occurred_on: Mapped[date] = mapped_column(Date)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    description: Mapped[str] = mapped_column(String(500), default="")
    raw_description: Mapped[str | None] = mapped_column(Text)
    counterparty: Mapped[str | None] = mapped_column(String(200))
    counterparty_vpa: Mapped[str | None] = mapped_column(String(200), index=True)
    payment_method: Mapped[PaymentMethod | None] = mapped_column(str_enum(PaymentMethod))
    reference: Mapped[str | None] = mapped_column(String(64), index=True)  # UTR / UPI ref / cheque no.
    balance_after: Mapped[Decimal | None] = mapped_column(MONEY)
    merchant_id: Mapped[int | None] = mapped_column(
        ForeignKey("merchant.id", ondelete="SET NULL"), index=True
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("category.id", ondelete="SET NULL"), index=True
    )
    category_source: Mapped[CategorySource | None] = mapped_column(str_enum(CategorySource))
    # Own account on the other side (card bill payment, EMI to loan, transfer to FD): not spending.
    counter_account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id", ondelete="SET NULL"))
    exclude_from_reports: Mapped[bool] = mapped_column(default=False)
    notes: Mapped[str | None] = mapped_column(Text)
    # Stable id from the source (UTR, hash of fields) so re-imports never duplicate.
    dedupe_key: Mapped[str | None] = mapped_column(String(128))


class CashTransactionTag(Base):
    __tablename__ = "cash_transaction_tag"

    cash_transaction_id: Mapped[int] = mapped_column(
        ForeignKey("cash_transaction.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[int] = mapped_column(
        ForeignKey("tag.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class FollowUp(TimestampsMixin, Base):
    """A reminder attached to a transaction, e.g. 'reimbursement due'."""

    __tablename__ = "follow_up"
    __table_args__ = (Index("ix_follow_up_status_due", "status", "due_on"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    cash_transaction_id: Mapped[int] = mapped_column(
        ForeignKey("cash_transaction.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    due_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[FollowUpStatus] = mapped_column(str_enum(FollowUpStatus), default=FollowUpStatus.PENDING)
    notes: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ParseCorrection(Base):
    """A user fix to parsed data; used as examples to improve parsers and LLM prompts."""

    __tablename__ = "parse_correction"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[Source] = mapped_column(str_enum(Source))
    source_ref: Mapped[str] = mapped_column(String(128), index=True)
    parser: Mapped[str] = mapped_column(String(64))
    field: Mapped[str] = mapped_column(String(64))
    parsed_value: Mapped[str | None] = mapped_column(Text)
    corrected_value: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
