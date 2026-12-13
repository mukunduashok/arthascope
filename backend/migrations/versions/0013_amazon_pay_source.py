"""Amazon Pay emails as an email source.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT INTO email_source (name, senders, extra_query, parser, enabled)"
            " VALUES ('amazon_pay', ARRAY['no-reply@amazonpay.in']::varchar[], '', 'amazon_pay', true)"
            " ON CONFLICT (name) DO NOTHING"
        )
    )


def downgrade() -> None:
    op.execute("DELETE FROM email_source WHERE name = 'amazon_pay'")
