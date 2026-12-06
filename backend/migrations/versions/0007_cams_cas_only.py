"""cams_cas: only Consolidated Account Statements, not fund-house confirmations.

SIP / purchase / redemption confirmations from @camsonline.com and @kfintech.com carry their own
passwords and nothing the CAS doesn't already have.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = "has:attachment filename:pdf -from:kcra@kfintech.com"
_NEW = f'{_OLD} subject:"Consolidated Account Statement"'


def upgrade() -> None:
    op.execute(sa.text("UPDATE email_source SET extra_query = :q WHERE name = 'cams_cas'").bindparams(q=_NEW))
    # Confirmations that were waiting for a password are no longer in scope.
    op.execute("DELETE FROM processed_email WHERE source = 'cams_cas' AND status = 'needs_password'")


def downgrade() -> None:
    op.execute(sa.text("UPDATE email_source SET extra_query = :q WHERE name = 'cams_cas'").bindparams(q=_OLD))
