"""Which backups to keep: the newest of each day of the last 7 days, each of the last 4 weeks and 6 months.

Windows are counted back from the newest backup (not the clock), so a long gap never makes old backups expire
before a new one exists, and nothing older than the windows is kept just because the history is sparse.
"""

from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta

DAILY, WEEKLY, MONTHLY = 7, 4, 6


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _month_index(day: date) -> int:
    return day.year * 12 + day.month


def to_delete[T](backups: Iterable[tuple[T, datetime]]) -> list[T]:
    """The ids of the backups outside the retention windows. The newest backup is always kept."""
    ordered = sorted(backups, key=lambda b: b[1], reverse=True)
    if not ordered:
        return []
    newest = ordered[0][1].date()
    keep: set[int] = set()  # positions in `ordered`

    def newest_per[K](period: Callable[[date], K], in_window: Callable[[date], bool]) -> None:
        seen: set[K] = set()
        for position, (_, created) in enumerate(ordered):
            day = created.date()
            if in_window(day) and (key := period(day)) not in seen:
                seen.add(key)  # ordered newest first: the first one of a period is its newest
                keep.add(position)

    newest_per(lambda d: d, lambda d: d > newest - timedelta(days=DAILY))
    newest_per(_week_start, lambda d: _week_start(d) > _week_start(newest) - timedelta(weeks=WEEKLY))
    newest_per(_month_index, lambda d: _month_index(d) > _month_index(newest) - MONTHLY)
    return [item for position, (item, _) in enumerate(ordered) if position not in keep]
