"""Goals, target allocation, budgets and recurring items (bills, SIPs, EMIs, premiums)."""

from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import MONEY, PERCENT, Base, TimestampsMixin, str_enum
from app.db.enums import AssetClass, Frequency, GoalKind, GoalStatus, RecurringKind


class Goal(TimestampsMixin, Base):
    __tablename__ = "goal"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("person.id", ondelete="SET NULL"))
    kind: Mapped[GoalKind] = mapped_column(str_enum(GoalKind))
    name: Mapped[str] = mapped_column(String(200))
    target_amount: Mapped[Decimal] = mapped_column(MONEY)  # in today's money
    target_date: Mapped[date | None] = mapped_column(Date)
    inflation_pct: Mapped[Decimal | None] = mapped_column(PERCENT)
    priority: Mapped[int] = mapped_column(SmallInteger, default=3)  # 1 = highest
    status: Mapped[GoalStatus] = mapped_column(str_enum(GoalStatus), default=GoalStatus.ACTIVE)
    notes: Mapped[str | None] = mapped_column(Text)


class GoalLink(Base):
    """Which account (or one instrument in it) funds a goal, and what share of it."""

    __tablename__ = "goal_link"
    __table_args__ = (
        UniqueConstraint("goal_id", "account_id", "instrument_id", postgresql_nulls_not_distinct=True),
        CheckConstraint("share_pct > 0 AND share_pct <= 100", name="share_pct_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    goal_id: Mapped[int] = mapped_column(ForeignKey("goal.id", ondelete="CASCADE"))
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"))
    instrument_id: Mapped[int | None] = mapped_column(ForeignKey("instrument.id", ondelete="CASCADE"))
    share_pct: Mapped[Decimal] = mapped_column(PERCENT, default=Decimal(100))


class AllocationTarget(TimestampsMixin, Base):
    """Target asset mix for the household (goal_id null) or for one goal."""

    __tablename__ = "allocation_target"
    __table_args__ = (UniqueConstraint("goal_id", "asset_class", postgresql_nulls_not_distinct=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    goal_id: Mapped[int | None] = mapped_column(ForeignKey("goal.id", ondelete="CASCADE"))
    asset_class: Mapped[AssetClass] = mapped_column(str_enum(AssetClass))
    target_pct: Mapped[Decimal] = mapped_column(PERCENT)
    band_pct: Mapped[Decimal] = mapped_column(
        PERCENT, default=Decimal(5)
    )  # rebalance when drift exceeds this


class Budget(TimestampsMixin, Base):
    """Monthly spending limit for a category, effective from `starts_on` until `ends_on` (null = open)."""

    __tablename__ = "budget"
    __table_args__ = (UniqueConstraint("category_id", "starts_on"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("category.id", ondelete="CASCADE"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)


class RecurringItem(TimestampsMixin, Base):
    """Expected repeating money movement: bill, subscription, SIP, EMI, premium, salary, FD maturity."""

    __tablename__ = "recurring_item"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[RecurringKind] = mapped_column(str_enum(RecurringKind))
    name: Mapped[str] = mapped_column(String(200))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"), index=True)
    instrument_id: Mapped[int | None] = mapped_column(ForeignKey("instrument.id", ondelete="SET NULL"))
    merchant_id: Mapped[int | None] = mapped_column(ForeignKey("merchant.id", ondelete="SET NULL"))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("category.id", ondelete="SET NULL"))
    amount: Mapped[Decimal | None] = mapped_column(MONEY)  # expected; < 0 for outflows
    frequency: Mapped[Frequency] = mapped_column(str_enum(Frequency))
    interval: Mapped[int] = mapped_column(SmallInteger, default=1)  # every N periods
    day_of_month: Mapped[int | None] = mapped_column(SmallInteger)
    starts_on: Mapped[date | None] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    next_due_on: Mapped[date | None] = mapped_column(Date, index=True)
    last_seen_on: Mapped[date | None] = mapped_column(Date)
    match_pattern: Mapped[str | None] = mapped_column(String(200))  # how detection recognises it
    auto_detected: Mapped[bool] = mapped_column(default=False)
    confidence: Mapped[Decimal | None] = mapped_column(PERCENT)
    reminder_days: Mapped[int | None] = mapped_column(SmallInteger)
    active: Mapped[bool] = mapped_column(default=True)
