"""Mailbox owners, and one account per demat / PRAN.

- gmail_account.owner_id: whose mailbox it is; bank accounts seen only there get that owner.
- A demat (DP id + client id) or NPS PRAN is unique on its own. Statements that named the depository
  participant differently (e.g. "FOURDEGREEWATER SERVICES" and later "WINT SECURITIES") created the
  same demat twice, so its holdings counted twice. Duplicates are merged into the oldest account.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Same statements as app.domain.accounts.MERGE_SQL (migrations don't import app code).
_MERGE = (
    """DELETE FROM holding_snapshot s USING holding_snapshot t
       WHERE s.account_id = :src AND t.account_id = :dst
         AND s.instrument_id = t.instrument_id AND s.as_of = t.as_of""",
    "UPDATE holding_snapshot SET account_id = :dst WHERE account_id = :src",
    """DELETE FROM investment_transaction s USING investment_transaction t
       WHERE s.account_id = :src AND t.account_id = :dst AND s.dedupe_key = t.dedupe_key""",
    "UPDATE investment_transaction SET account_id = :dst WHERE account_id = :src",
    """DELETE FROM cash_transaction s USING cash_transaction t
       WHERE s.account_id = :src AND t.account_id = :dst AND s.dedupe_key = t.dedupe_key""",
    "UPDATE cash_transaction SET account_id = :dst WHERE account_id = :src",
    "UPDATE cash_transaction SET counter_account_id = :dst WHERE counter_account_id = :src",
    """DELETE FROM balance_snapshot s USING balance_snapshot t
       WHERE s.account_id = :src AND t.account_id = :dst AND s.as_of = t.as_of AND s.source = t.source""",
    "UPDATE balance_snapshot SET account_id = :dst WHERE account_id = :src",
    """DELETE FROM goal_link s USING goal_link t
       WHERE s.account_id = :src AND t.account_id = :dst AND s.goal_id = t.goal_id
         AND s.instrument_id IS NOT DISTINCT FROM t.instrument_id""",
    "UPDATE goal_link SET account_id = :dst WHERE account_id = :src",
    "UPDATE recurring_item SET account_id = :dst WHERE account_id = :src",
    "DELETE FROM valuation WHERE account_id = :src",
    """UPDATE account d SET owner_id = coalesce(d.owner_id, s.owner_id),
                            institution_id = coalesce(d.institution_id, s.institution_id)
       FROM account s WHERE d.id = :dst AND s.id = :src""",
    "DELETE FROM account WHERE id = :src",
)


def upgrade() -> None:
    op.add_column("gmail_account", sa.Column("owner_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "gmail_account_owner_id_fkey", "gmail_account", "person", ["owner_id"], ["id"], ondelete="SET NULL"
    )
    conn = op.get_bind()
    dupes = conn.execute(
        sa.text(
            """SELECT array_agg(id ORDER BY id) FROM account
               WHERE kind IN ('demat', 'nps') AND identifier IS NOT NULL
               GROUP BY kind, identifier HAVING count(*) > 1"""
        )
    ).scalars()
    for ids in list(dupes):
        keep, *others = ids
        for other in others:
            for statement in _MERGE:
                conn.execute(sa.text(statement), {"src": other, "dst": keep})


def downgrade() -> None:
    op.drop_constraint("gmail_account_owner_id_fkey", "gmail_account", type_="foreignkey")
    op.drop_column("gmail_account", "owner_id")
