"""Instruments, market data and the investment ledger."""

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
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    MONEY,
    PRICE,
    UNITS,
    Base,
    EditableMixin,
    ProvenanceMixin,
    Source,
    TimestampsMixin,
    str_enum,
)
from app.db.enums import AssetClass, InstrumentKind, InvestmentTxnKind


class Instrument(TimestampsMixin, Base):
    """Anything with a value: public securities (MF, stock, bond, NPS scheme, index, FX) or private
    assets that belong to one account (your FD, PPF, EPF, property)."""

    __tablename__ = "instrument"
    __table_args__ = (Index("ix_instrument_kind_asset_class", "kind", "asset_class"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[InstrumentKind] = mapped_column(str_enum(InstrumentKind))
    name: Mapped[str] = mapped_column(String(300))
    isin: Mapped[str | None] = mapped_column(String(12), unique=True)
    amfi_code: Mapped[str | None] = mapped_column(String(16), unique=True)
    nse_symbol: Mapped[str | None] = mapped_column(String(32), index=True)
    bse_code: Mapped[str | None] = mapped_column(String(16), index=True)
    asset_class: Mapped[AssetClass] = mapped_column(str_enum(AssetClass))
    category: Mapped[str | None] = mapped_column(String(100))  # e.g. "Flexi Cap", "Gilt", "Large Cap"
    plan: Mapped[str | None] = mapped_column(String(16))  # direct / regular
    option: Mapped[str | None] = mapped_column(String(16))  # growth / idcw
    issuer_id: Mapped[int | None] = mapped_column(ForeignKey("institution.id", ondelete="SET NULL"))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    maturity_date: Mapped[date | None] = mapped_column(Date, index=True)
    is_private: Mapped[bool] = mapped_column(default=False)
    # Kind-specific terms (coupon, frequency, face value, rate, compounding, lock-in...), validated in code.
    terms: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class InstrumentMetric(Base):
    """Time-varying facts: expense ratio, AUM, credit rating, equity %, EPF rate per FY..."""

    __tablename__ = "instrument_metric"

    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instrument.id", ondelete="CASCADE"), primary_key=True
    )
    metric: Mapped[str] = mapped_column(String(64), primary_key=True)
    as_of: Mapped[date] = mapped_column(Date, primary_key=True)
    value: Mapped[Decimal | None] = mapped_column(PRICE)
    text_value: Mapped[str | None] = mapped_column(String(200))
    source: Mapped[Source] = mapped_column(str_enum(Source), default=Source.API)


class Price(Base):
    """Daily close / NAV, manual valuations (property, gold) and FX rates."""

    __tablename__ = "price"

    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instrument.id", ondelete="CASCADE"), primary_key=True
    )
    price_date: Mapped[date] = mapped_column(Date, primary_key=True)
    price: Mapped[Decimal] = mapped_column(PRICE)
    source: Mapped[Source] = mapped_column(str_enum(Source), default=Source.API)


class InvestmentTransaction(TimestampsMixin, ProvenanceMixin, EditableMixin, Base):
    """A change to a holding. `amount` is the cash flow to you (buy < 0, sell/dividend/coupon > 0);
    `units` > 0 adds to the holding. XIRR uses `amount` directly."""

    __tablename__ = "investment_transaction"
    __table_args__ = (
        UniqueConstraint("account_id", "dedupe_key"),
        Index("ix_investment_transaction_holding", "account_id", "instrument_id", "trade_date"),
        Index("ix_investment_transaction_date", "trade_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id", ondelete="RESTRICT"))
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instrument.id", ondelete="RESTRICT"), index=True)
    trade_date: Mapped[date] = mapped_column(Date)
    kind: Mapped[InvestmentTxnKind] = mapped_column(str_enum(InvestmentTxnKind))
    units: Mapped[Decimal | None] = mapped_column(UNITS)
    price: Mapped[Decimal | None] = mapped_column(PRICE)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    charges: Mapped[Decimal] = mapped_column(MONEY, default=Decimal(0))  # brokerage, stamp duty, STT...
    description: Mapped[str | None] = mapped_column(String(500))
    # The bank-side of the same event (SIP debit, redemption credit), when matched. Many-to-one:
    # one bank debit can fund several SIPs (e.g. Groww's combined debit).
    cash_transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("cash_transaction.id", ondelete="SET NULL"), index=True
    )
    # Kind-specific extras, e.g. NPS/EPF {"employer": ..., "employee": ...}.
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    notes: Mapped[str | None] = mapped_column(Text)
    dedupe_key: Mapped[str | None] = mapped_column(String(128))


class HoldingSnapshot(Base):
    """A position exactly as a statement reported it (CAS, NPS statement, manual)."""

    __tablename__ = "holding_snapshot"
    __table_args__ = (UniqueConstraint("account_id", "instrument_id", "as_of"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"))
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instrument.id", ondelete="RESTRICT"), index=True)
    as_of: Mapped[date] = mapped_column(Date)
    units: Mapped[Decimal | None] = mapped_column(UNITS)
    price: Mapped[Decimal | None] = mapped_column(PRICE)
    value: Mapped[Decimal] = mapped_column(MONEY)
    cost: Mapped[Decimal | None] = mapped_column(MONEY)
    source: Mapped[Source] = mapped_column(str_enum(Source), default=Source.MANUAL)
    source_ref: Mapped[str | None] = mapped_column(String(128))


class Valuation(Base):
    """Daily computed value per account (+ instrument). instrument_id is null for cash accounts."""

    __tablename__ = "valuation"
    __table_args__ = (
        UniqueConstraint("as_of", "account_id", "instrument_id", postgresql_nulls_not_distinct=True),
        Index("ix_valuation_account_as_of", "account_id", "as_of"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    as_of: Mapped[date] = mapped_column(Date)
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"))
    instrument_id: Mapped[int | None] = mapped_column(ForeignKey("instrument.id", ondelete="CASCADE"))
    units: Mapped[Decimal | None] = mapped_column(UNITS)
    price: Mapped[Decimal | None] = mapped_column(PRICE)
    value: Mapped[Decimal] = mapped_column(MONEY)  # in INR
    invested: Mapped[Decimal | None] = mapped_column(MONEY)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
