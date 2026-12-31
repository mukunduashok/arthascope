"""Read every State Bank of India alert sender, not only the account alerts.

SBI sends transactions from several addresses of one domain: account alerts (`cbsalerts.sbi@`), NEFT credits
and debits (`neftinfo.itps@`) and YONO transfers (`yonobysbi@`). The default `bank_alerts` source listed only
the first, so the others were never fetched. A source whose SBI sender was edited is left as it is.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-31
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ONE = "cbsalerts.sbi@alerts.sbi.bank.in"
_ALL = "*@alerts.sbi.bank.in"


def _replace(old: str, new: str) -> None:
    op.execute(
        f"""
        UPDATE email_source
        SET senders = ARRAY(SELECT s FROM unnest(array_append(array_remove(senders, '{old}'), '{new}')) s
                            ORDER BY s)
        WHERE name = 'bank_alerts' AND '{old}' = ANY (senders) AND NOT '{new}' = ANY (senders)
        """  # noqa: S608  (constants above, no user input)
    )


def upgrade() -> None:
    _replace(_ONE, _ALL)


def downgrade() -> None:
    _replace(_ALL, _ONE)
