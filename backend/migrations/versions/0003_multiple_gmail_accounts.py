"""Multiple Gmail accounts: sync state and processed emails are tracked per account.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "gmail_sync_state",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=200), nullable=True),
        sa.ForeignKeyConstraint(["account_id"], ["gmail_account.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source"], ["email_source.name"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("account_id", "source"),
    )
    # Until now there was at most one account, so existing progress belongs to it.
    op.execute(
        """
        INSERT INTO gmail_sync_state (account_id, source, last_synced_at, last_error)
        SELECT a.id, s.name, s.last_synced_at, s.last_error
        FROM gmail_account a CROSS JOIN email_source s
        WHERE s.last_synced_at IS NOT NULL OR s.last_error IS NOT NULL
        """
    )
    op.drop_column("email_source", "last_synced_at")
    op.drop_column("email_source", "last_error")

    op.add_column("processed_email", sa.Column("account_id", sa.Integer(), nullable=True))
    op.execute("UPDATE processed_email SET account_id = (SELECT min(id) FROM gmail_account)")
    op.execute("DELETE FROM processed_email WHERE account_id IS NULL")  # orphans: no account to re-fetch from
    op.alter_column("processed_email", "account_id", nullable=False)
    op.create_foreign_key(
        "processed_email_account_id_fkey",
        "processed_email",
        "gmail_account",
        ["account_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint("processed_email_pkey", "processed_email", type_="primary")
    op.create_primary_key("processed_email_pkey", "processed_email", ["account_id", "gmail_id"])


def downgrade() -> None:
    # Keeps only the first account's rows, as the old schema can't tell accounts apart.
    op.execute("DELETE FROM processed_email WHERE account_id <> (SELECT min(id) FROM gmail_account)")
    op.drop_constraint("processed_email_pkey", "processed_email", type_="primary")
    op.create_primary_key("processed_email_pkey", "processed_email", ["gmail_id"])
    op.drop_constraint("processed_email_account_id_fkey", "processed_email", type_="foreignkey")
    op.drop_column("processed_email", "account_id")

    op.add_column("email_source", sa.Column("last_error", sa.String(length=200), nullable=True))
    op.add_column("email_source", sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        """
        UPDATE email_source s SET last_synced_at = st.last_synced_at, last_error = st.last_error
        FROM gmail_sync_state st
        WHERE st.source = s.name AND st.account_id = (SELECT min(id) FROM gmail_account)
        """
    )
    op.drop_table("gmail_sync_state")
