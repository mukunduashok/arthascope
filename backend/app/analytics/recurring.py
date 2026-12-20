"""Regular payments and income you entered, when each is next due, and what they add up to.

Entries are yours, added by hand or from a transaction; nothing is detected or matched against transactions,
and an entry belongs to no account (one month's payment can come from savings, the next from a card). An entry
keeps one due date; the next one follows from its frequency, so a due date that has passed moves on by itself.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import count

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import Frequency
from app.db.models import Category, RecurringItem

FREQUENCIES = (
    Frequency.WEEKLY,
    Frequency.MONTHLY,
    Frequency.QUARTERLY,
    Frequency.HALF_YEARLY,
    Frequency.YEARLY,
)
_STEP_MONTHS = {Frequency.MONTHLY: 1, Frequency.QUARTERLY: 3, Frequency.HALF_YEARLY: 6, Frequency.YEARLY: 12}
_PER_MONTH = {
    Frequency.WEEKLY: Decimal(52) / 12,
    Frequency.MONTHLY: Decimal(1),
    Frequency.QUARTERLY: Decimal(1) / 3,
    Frequency.HALF_YEARLY: Decimal(1) / 6,
    Frequency.YEARLY: Decimal(1) / 12,
}
DUE_SOON = timedelta(days=30)
_CENT = Decimal("0.01")


def add_months(day: date, months: int) -> date:
    """The same day `months` later, or the month's last day when it is shorter (31 Jan + 1 → 28 Feb)."""
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    last = (date(year + (month + 1) // 12, (month + 1) % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month + 1, min(day.day, last))


def due_dates(first: date, frequency: Frequency) -> Iterator[date]:
    """Every due date from `first` on. Months are counted from `first`, so 31 Jan monthly is due on 28 Feb and
    31 Mar, not drifting to the 28th."""
    for k in count():
        if frequency == Frequency.WEEKLY:
            yield first + timedelta(weeks=k)
        else:
            yield add_months(first, k * _STEP_MONTHS[frequency])


def next_due(first: date, frequency: Frequency, today: date) -> date:
    return next(d for d in due_dates(first, frequency) if d >= today)


@dataclass(frozen=True, slots=True)
class RecurringEntry:
    id: int
    name: str
    category_id: int | None
    category: str | None
    amount: Decimal  # < 0 for a payment, > 0 for income
    frequency: Frequency
    due_on: date  # next due date, today or later
    days_until: int
    per_month: Decimal  # amount spread over a month (a yearly ₹12,000 is ₹1,000 a month)
    due_soon: Decimal  # total of its due dates in the next `DUE_SOON` (a weekly one is due 4 or 5 times)


@dataclass(frozen=True, slots=True)
class RecurringReport:
    entries: list[RecurringEntry]  # by next due date
    monthly_out: Decimal  # payments per month, as a positive amount
    monthly_in: Decimal
    due_soon_out: Decimal  # payments due in the next `DUE_SOON`, as a positive amount
    due_soon_in: Decimal


def entry(item: RecurringItem, category: str | None, today: date) -> RecurringEntry:
    if item.amount is None or item.next_due_on is None:  # required by the API; older rows could lack them
        raise ValueError(f"recurring item {item.id} has no amount or due date")
    due = next_due(item.next_due_on, item.frequency, today)
    occurrences = 0
    for d in due_dates(due, item.frequency):
        if d > today + DUE_SOON:
            break
        occurrences += 1
    return RecurringEntry(
        id=item.id,
        name=item.name,
        category_id=item.category_id,
        category=category,
        amount=item.amount,
        frequency=item.frequency,
        due_on=due,
        days_until=(due - today).days,
        per_month=(item.amount * _PER_MONTH[item.frequency]).quantize(_CENT),
        due_soon=item.amount * occurrences,
    )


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
    return RecurringReport(
        entries=entries,
        monthly_out=-sum((e.per_month for e in entries if e.amount < 0), Decimal(0)),
        monthly_in=sum((e.per_month for e in entries if e.amount > 0), Decimal(0)),
        due_soon_out=-sum((e.due_soon for e in entries if e.amount < 0), Decimal(0)),
        due_soon_in=sum((e.due_soon for e in entries if e.amount > 0), Decimal(0)),
    )
