"""Several PDF passwords per source; route KFintech NPS statements to the nps source.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PDF_ONLY = "has:attachment filename:pdf"
_NPS_SENDER = "kcra@kfintech.com"


def upgrade() -> None:
    # No passwords have been stored yet, so the table is rebuilt rather than migrated row by row.
    op.drop_table("pdf_password")
    op.create_table(
        "pdf_password",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "source", sa.String(64), sa.ForeignKey("email_source.name", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("password_enc", sa.LargeBinary(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source", "label"),
    )

    # KFintech's CRA (NPS) mails statements from kcra@; they were caught by cams_cas (*@kfintech.com).
    op.execute(
        sa.text(
            "UPDATE email_source SET senders = ARRAY[:s]::varchar[], enabled = true WHERE name = 'nps'"
        ).bindparams(s=_NPS_SENDER)
    )
    op.execute(
        sa.text("UPDATE email_source SET extra_query = :q WHERE name = 'cams_cas'").bindparams(
            q=f"{_PDF_ONLY} -from:{_NPS_SENDER}"
        )
    )
    # Unparsed cams_cas emails are forgotten so the next sync routes them correctly (no data to lose).
    op.execute("DELETE FROM processed_email WHERE source = 'cams_cas' AND status = 'pending'")
    op.execute("DELETE FROM gmail_sync_state WHERE source = 'cams_cas'")


def downgrade() -> None:
    op.execute(
        sa.text("UPDATE email_source SET extra_query = :q WHERE name = 'cams_cas'").bindparams(q=_PDF_ONLY)
    )
    op.execute("UPDATE email_source SET senders = ARRAY[]::varchar[], enabled = false WHERE name = 'nps'")
    op.drop_table("pdf_password")
    op.create_table(
        "pdf_password",
        sa.Column(
            "source", sa.String(64), sa.ForeignKey("email_source.name", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("password_enc", sa.LargeBinary(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
