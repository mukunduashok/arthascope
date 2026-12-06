"""Credit card billing cycles: where each one starts and ends, and what was charged in it.

A card's statement is generated on its statement day, so a cycle runs from the day after the previous
statement day up to and including this month's one. Months shorter than the statement day (31 in
February) end on their last day. The card alerts we read only carry purchases and refunds, so a cycle's
"outstanding" is what it added to the bill, not the card's balance.
"""

from calendar import monthrange
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db.models import CashTransaction

STATEMENT_DAY_KEY = "statement_day"  # in Account.details


@dataclass(frozen=True, slots=True)
class Cycle:
    start: date
    end: date  # inclusive
    spent: Decimal  # purchases and fees, positive
    credits: Decimal  # refunds and payments seen on the card, positive
    transactions: int

    @property
    def outstanding(self) -> Decimal:
        return self.spent - self.credits


def _end_of(month_index: int, statement_day: int) -> date:
    year, month = divmod(month_index, 12)
    return date(year, month + 1, min(statement_day, monthrange(year, month + 1)[1]))


def cycle_bounds(statement_day: int, day: date, *, back: int = 0) -> tuple[date, date]:
    """First and last day of the cycle containing `day`, or of the one `back` cycles earlier."""
    index = day.year * 12 + day.month - 1
    if day > _end_of(index, statement_day):
        index += 1
    index -= back
    return _end_of(index - 1, statement_day) + timedelta(days=1), _end_of(index, statement_day)


def cycles_of(
    session: Session, statement_days: Mapping[int, int], today: date, *, count: int
) -> dict[int, list[Cycle]]:
    """The latest `count` cycles (newest first, the current one included) of each card, keyed by account
    id. `statement_days` maps account id to statement day. One query for all the cards."""
    if not statement_days:
        return {}
    bounds = {
        account_id: [cycle_bounds(day, today, back=n) for n in range(count)]
        for account_id, day in statement_days.items()
    }
    earliest = min(b[-1][0] for b in bounds.values())
    rows = session.execute(
        select(
            CashTransaction.account_id,
            CashTransaction.occurred_on,
            func.coalesce(func.sum(case((CashTransaction.amount < 0, -CashTransaction.amount), else_=0)), 0),
            func.coalesce(func.sum(case((CashTransaction.amount > 0, CashTransaction.amount), else_=0)), 0),
            func.count(),
        )
        .where(
            CashTransaction.deleted_at.is_(None),
            CashTransaction.account_id.in_(bounds),
            CashTransaction.occurred_on >= earliest,
        )
        .group_by(CashTransaction.account_id, CashTransaction.occurred_on)
    )
    days: defaultdict[int, list[tuple[date, Decimal, Decimal, int]]] = defaultdict(list)
    for account_id, day, spent, credits, n in rows:
        days[account_id].append((day, spent, credits, n))
    return {
        account_id: [
            Cycle(
                start=start,
                end=end,
                spent=sum((s for d, s, _, _ in days[account_id] if start <= d <= end), Decimal(0)),
                credits=sum((c for d, _, c, _ in days[account_id] if start <= d <= end), Decimal(0)),
                transactions=sum(n for d, _, _, n in days[account_id] if start <= d <= end),
            )
            for start, end in account_bounds
        ]
        for account_id, account_bounds in bounds.items()
    }
