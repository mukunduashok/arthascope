"""Regular payments keep their due date until marked done.

Until now a passed due date moved on by itself, so a stored date in the past meant "paid". Each entry's stored
date becomes the anchor of its series (`starts_on`) and its due date moves to the first one from today (India
time), which is what the app showed; from now on a passed date stays due until it is marked done.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-20
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STEP_MONTHS = {"monthly": 1, "quarterly": 3, "half_yearly": 6, "yearly": 12}


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    last = (date(year + (month + 1) // 12, (month + 1) % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month + 1, min(day.day, last))


def _first_from(anchor: date, frequency: str, today: date) -> date:
    k = 0
    while True:
        if frequency == "weekly":
            d = anchor + timedelta(weeks=k)
        else:
            d = _add_months(anchor, k * _STEP_MONTHS[frequency])
        if d >= today:
            return d
        k += 1


def upgrade() -> None:
    today = (datetime.now(UTC) + timedelta(hours=5, minutes=30)).date()  # India time, no DST
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT id, next_due_on, frequency FROM recurring_item WHERE next_due_on IS NOT NULL"
            " AND frequency IN ('weekly', 'monthly', 'quarterly', 'half_yearly', 'yearly')"
        )
    ).all()
    if rows:
        conn.execute(
            sa.text("UPDATE recurring_item SET starts_on = :anchor, next_due_on = :due WHERE id = :id"),
            [{"anchor": due, "due": _first_from(due, freq, today), "id": id_} for id_, due, freq in rows],
        )


def downgrade() -> None:
    """Nothing to undo: the older code moves a passed due date on by itself and ignores `starts_on`."""
