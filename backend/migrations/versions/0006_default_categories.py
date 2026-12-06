"""Default spending categories (the ones used in financial-coach, plus Investment).

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CATEGORIES = {
    "income": ["Income", "Deposit"],
    "transfer": ["Transfer"],
    "investment": ["Investment"],
    "expense": [
        "Bills & Utilities",
        "Business",
        "Charity",
        "Devotional",
        "Education",
        "Entertainment",
        "Food & Dining",
        "Gift",
        "Groceries",
        "Health & Fitness",
        "Households",
        "Other",
        "Personal Care",
        "Shopping",
        "Subscription",
        "Transportation",
        "Travel",
        "Withdrawal",
    ],
}


def upgrade() -> None:
    category = sa.table(
        "category",
        sa.column("name", sa.String),
        sa.column("kind", sa.String),
        sa.column("is_default", sa.Boolean),
    )
    op.bulk_insert(
        category,
        [{"name": n, "kind": kind, "is_default": True} for kind, names in _CATEGORIES.items() for n in names],
    )


def downgrade() -> None:
    op.execute("DELETE FROM category WHERE is_default AND parent_id IS NULL")
