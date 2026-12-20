"""Regular payments and income you entered, when each is next due, and what they add up to.

Entries are yours, added by hand or from a transaction; nothing is detected or matched against transactions,
and an entry belongs to no account (one month's payment can come from savings, the next from a card). A due
date stays due, overdue once passed, until you mark it done (`domain/recurring.py`).
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import takewhile

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.spending import month_start
from app.db.enums import Frequency
from app.db.models import Category, RecurringItem
from app.domain.recurring import unpaid_dates

FREQUENCIES = (
    Frequency.WEEKLY,
    Frequency.MONTHLY,
    Frequency.QUARTERLY,
    Frequency.HALF_YEARLY,
    Frequency.YEARLY,
)
_PER_MONTH = {
    Frequency.WEEKLY: Decimal(52) / 12,
    Frequency.MONTHLY: Decimal(1),
    Frequency.QUARTERLY: Decimal(1) / 3,
    Frequency.HALF_YEARLY: Decimal(1) / 6,
    Frequency.YEARLY: Decimal(1) / 12,
}
DUE_SOON = timedelta(days=30)
_CENT = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class RecurringEntry:
    id: int
    name: str
    category_id: int | None
    category: str | None
    amount: Decimal  # < 0 for a payment, > 0 for income
    frequency: Frequency
    due_on: date  # next unpaid due date; before today when overdue
    days_until: int  # < 0 when overdue
    per_month: Decimal  # amount spread over a month (a yearly ₹12,000 is ₹1,000 a month)
    # Totals of its unpaid due dates, overdue ones included, up to: `DUE_SOON` from today, the end of this
    # month, the end of this year (a weekly one counts each time it is due).
    due_soon: Decimal
    pending_month: Decimal
    pending_year: Decimal


@dataclass(frozen=True, slots=True)
class RecurringReport:
    entries: list[RecurringEntry]  # by next due date
    # Payments as positive amounts, income apart.
    monthly_out: Decimal  # spread per month
    monthly_in: Decimal
    due_soon_out: Decimal
    due_soon_in: Decimal
    pending_month_out: Decimal
    pending_month_in: Decimal
    pending_year_out: Decimal
    pending_year_in: Decimal


def entry(item: RecurringItem, category: str | None, today: date) -> RecurringEntry:
    amount, due = item.amount, item.next_due_on
    if amount is None or due is None:  # required by the API; older rows could lack them
        raise ValueError(f"recurring item {item.id} has no amount or due date")
    soon, year_end = today + DUE_SOON, date(today.year, 12, 31)
    month_end = month_start(today, -1) - timedelta(days=1)
    dates = list(takewhile(lambda d: d <= max(soon, year_end), unpaid_dates(item)))

    def total(until: date) -> Decimal:
        return amount * sum(1 for d in dates if d <= until)

    return RecurringEntry(
        id=item.id,
        name=item.name,
        category_id=item.category_id,
        category=category,
        amount=amount,
        frequency=item.frequency,
        due_on=due,
        days_until=(due - today).days,
        per_month=(amount * _PER_MONTH[item.frequency]).quantize(_CENT),
        due_soon=total(soon),
        pending_month=total(month_end),
        pending_year=total(year_end),
    )


def _split(values: list[tuple[Decimal, Decimal]]) -> tuple[Decimal, Decimal]:
    """(payments as a positive amount, income) of (entry amount, total) pairs."""
    out = -sum((v for a, v in values if a < 0), Decimal(0))
    return out, sum((v for a, v in values if a > 0), Decimal(0))


def recurring_report(session: Session, today: date) -> RecurringReport:
    rows = session.execute(
        select(RecurringItem, Category.name)
        .outerjoin(Category, RecurringItem.category_id == Category.id)
        .where(
            RecurringItem.amount.isnot(None),
            RecurringItem.next_due_on.isnot(None),
            RecurringItem.frequency.in_(FREQUENCIES),
        )
    )
    entries = [entry(item, category, today) for item, category in rows]
    entries.sort(key=lambda e: (e.due_on, e.name))
    monthly_out, monthly_in = _split([(e.amount, e.per_month) for e in entries])
    due_soon_out, due_soon_in = _split([(e.amount, e.due_soon) for e in entries])
    month_out, month_in = _split([(e.amount, e.pending_month) for e in entries])
    year_out, year_in = _split([(e.amount, e.pending_year) for e in entries])
    return RecurringReport(
        entries=entries,
        monthly_out=monthly_out,
        monthly_in=monthly_in,
        due_soon_out=due_soon_out,
        due_soon_in=due_soon_in,
        pending_month_out=month_out,
        pending_month_in=month_in,
        pending_year_out=year_out,
        pending_year_in=year_in,
    )
