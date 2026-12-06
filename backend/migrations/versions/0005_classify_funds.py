"""Reclassify existing fund instruments: ETFs held in demat and gold/silver/debt funds by name.

Same rules as app/domain/classify.py at the time of writing (kept inline so this migration never changes).

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATEMENTS = [
    """UPDATE instrument SET kind = 'etf'
       WHERE kind = 'mutual_fund' AND (upper(name) LIKE '%ETF%' OR upper(name) LIKE '%BEES%')
         AND upper(name) NOT LIKE '%FOF%' AND upper(name) NOT LIKE '%FUND OF FUND%'""",
    """UPDATE instrument SET asset_class = 'gold'
       WHERE kind IN ('mutual_fund', 'etf') AND upper(name) LIKE '%GOLD%'""",
    """UPDATE instrument SET asset_class = 'alternative'
       WHERE kind IN ('mutual_fund', 'etf') AND upper(name) LIKE '%SILVER%'""",
    """UPDATE instrument SET asset_class = 'debt'
       WHERE kind IN ('mutual_fund', 'etf') AND asset_class NOT IN ('gold', 'alternative')
         AND upper(name) ~ '(LIQUID|GILT|G-SEC|G- SEC|BOND|SDL|DEBT|MONEY MARKET|OVERNIGHT|TREASURY)'""",
    """UPDATE instrument SET asset_class = 'equity'
       WHERE asset_class = 'other'
         AND (kind = 'etf' OR (kind = 'mutual_fund' AND upper(name) LIKE '%INDEX%'))""",
]


def upgrade() -> None:
    for statement in _STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    pass  # data fix only; the old values were wrong
