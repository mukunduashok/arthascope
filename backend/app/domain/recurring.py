"""Due dates of regular payments and marking one done.

An entry stores its next unpaid due date (`next_due_on`), past or future: a passed one stays due (overdue)
until it is marked done. `starts_on` anchors the series, so months are counted from it and 31 Jan monthly is
due on 28 Feb and then 31 Mar, not drifting to the 28th. Rows without an anchor fall back to the due date.
"""

from collections.abc import Iterator
from datetime import date, timedelta
from itertools import count

from app.db.enums import Frequency
from app.db.models import RecurringItem

STEP_MONTHS = {Frequency.MONTHLY: 1, Frequency.QUARTERLY: 3, Frequency.HALF_YEARLY: 6, Frequency.YEARLY: 12}


def add_months(day: date, months: int) -> date:
    """The same day `months` later, or the month's last day when it is shorter (31 Jan + 1 → 28 Feb)."""
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    last = (date(year + (month + 1) // 12, (month + 1) % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month + 1, min(day.day, last))


def due_dates(first: date, frequency: Frequency) -> Iterator[date]:
    """Every due date of the series that starts on `first`."""
    for k in count():
        if frequency == Frequency.WEEKLY:
            yield first + timedelta(weeks=k)
        else:
            yield add_months(first, k * STEP_MONTHS[frequency])


def unpaid_dates(item: RecurringItem) -> Iterator[date]:
    """The entry's due dates from its next unpaid one on."""
    if item.next_due_on is None:
        return iter(())
    due = item.next_due_on
    return (d for d in due_dates(item.starts_on or due, item.frequency) if d >= due)


def set_schedule(item: RecurringItem, *, frequency: Frequency, due_on: date) -> None:
    """A changed date or frequency starts a new series; an unchanged one keeps its anchor."""
    if item.next_due_on != due_on or item.frequency != frequency:
        item.starts_on = item.next_due_on = due_on
        item.frequency = frequency


def mark_done(item: RecurringItem) -> None:
    """The next unpaid due date is paid: the one after it becomes due."""
    item.starts_on = item.starts_on or item.next_due_on  # keep the series' anchor from here on
    dates = unpaid_dates(item)
    next(dates)
    item.next_due_on = next(dates)


def undo_done(item: RecurringItem) -> bool:
    """Back to the due date before the next unpaid one; False when the series starts there."""
    anchor, due = item.starts_on or item.next_due_on, item.next_due_on
    if anchor is None or due is None:
        return False
    previous = None
    for d in due_dates(anchor, item.frequency):
        if d >= due:
            break
        previous = d
    if previous is None:
        return False
    item.next_due_on = previous
    return True
