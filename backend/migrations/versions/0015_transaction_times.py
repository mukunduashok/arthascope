"""Give stored transactions a time: when their email arrived.

Few bank alerts state a time, so from now on a transaction without one takes the moment its email arrived, as
long as that was on the transaction's day in India (parsers: `arrival_time`). This fills in the transactions
already stored the same way, from `processed_email.received_at`; no email is read again. Uploaded files have
no arrival time and stay without one.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-31
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE cash_transaction c
        SET occurred_at = p.received_at
        FROM processed_email p
        WHERE c.occurred_at IS NULL AND c.source = 'gmail'
          AND c.source_ref = p.account_id || ':' || p.gmail_id
          AND (p.received_at AT TIME ZONE 'Asia/Kolkata')::date = c.occurred_on
        """
    )


def downgrade() -> None:
    """Nothing to undo: the older code never reads the time."""
