"""Re-read bank alerts that were marked parsed but stored nothing.

Before parser 10 a reused bank reference (a monthly NACH mandate's UMRN, the UPI reference of a reversal) made
the insert a silent no-op, so the alert counted as parsed with no transaction. Putting those emails back to
`pending` makes the next sync read them again; the ones whose transaction really is stored under the same
reference are read again to no effect.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE processed_email p
        SET status = 'pending', parser_version = NULL, error_code = NULL
        WHERE p.source = 'bank_alerts' AND p.status = 'parsed'
          AND NOT EXISTS (
              SELECT 1 FROM cash_transaction c WHERE c.source_ref = p.account_id || ':' || p.gmail_id)
          AND NOT EXISTS (
              SELECT 1 FROM balance_snapshot b WHERE b.source_ref = p.account_id || ':' || p.gmail_id)
        """
    )


def downgrade() -> None:
    """Nothing to undo: the emails are parsed again by the next sync."""
