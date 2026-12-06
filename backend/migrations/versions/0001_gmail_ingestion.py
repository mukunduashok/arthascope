"""Gmail ingestion tables and default email sources.

Revision ID: 0001
Revises:
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BANK_KEYWORDS = (
    "debit OR debited OR credit OR credited OR transaction OR spent OR received OR payment"
    " OR purchase OR transfer OR withdrawal OR deposit OR balance"
)
_PDF_ONLY = "has:attachment filename:pdf"

# Kept inline (not imported from app code) so this migration never changes after it ships.
DEFAULT_SOURCES = [
    {
        "name": "bank_alerts",
        "parser": "bank_alert",
        "extra_query": _BANK_KEYWORDS,
        "enabled": True,
        "senders": [
            "*@axisbank.com",
            "*@bankofbaroda.com",
            "*@cityunionbank.org",
            "*@hdfcbank.net",
            "*@icici.bank.in",
            "*@kotak.com",
            "*@pnbindia.in",
            "*@sbicard.com",
            "*@yesbank.in",
            "alerts@hdfcbank.bank.in",
            "cbsalerts.sbi@alerts.sbi.bank.in",
        ],
    },
    {
        "name": "wint_wealth",
        "parser": "wint",
        "extra_query": "",
        "enabled": True,
        "senders": ["*@wintwealth.com"],
    },
    {
        "name": "cdsl_cas",
        "parser": "cas",
        "extra_query": _PDF_ONLY,
        "enabled": True,
        "senders": ["*@cdslstatement.com"],
    },
    {
        "name": "nsdl_cas",
        "parser": "cas",
        "extra_query": _PDF_ONLY,
        "enabled": True,
        "senders": ["*@nsdl.co.in"],
    },
    {
        "name": "cams_cas",
        "parser": "cas",
        "extra_query": _PDF_ONLY,
        "enabled": True,
        "senders": ["*@camsonline.com", "*@kfintech.com"],
    },
    # Sender not known yet; enable from Settings once added.
    {"name": "nps", "parser": "nps", "extra_query": _PDF_ONLY, "enabled": False, "senders": []},
]


def upgrade() -> None:
    op.create_table(
        "gmail_account",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("refresh_token_enc", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("connected_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    email_source = op.create_table(
        "email_source",
        sa.Column("name", sa.String(64), primary_key=True),
        sa.Column("senders", postgresql.ARRAY(sa.String(320)), nullable=False),
        sa.Column("extra_query", sa.String(500), nullable=False),
        sa.Column("parser", sa.String(64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(200)),
    )
    op.create_table(
        "pdf_password",
        sa.Column(
            "source", sa.String(64), sa.ForeignKey("email_source.name", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("password_enc", sa.LargeBinary(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "processed_email",
        sa.Column("gmail_id", sa.String(32), primary_key=True),
        sa.Column(
            "source", sa.String(64), sa.ForeignKey("email_source.name", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("parser_version", sa.String(32)),
        sa.Column("error_code", sa.Text()),
        sa.Column("processed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_processed_email_source", "processed_email", ["source"])
    op.create_index("ix_processed_email_status", "processed_email", ["status"])
    op.bulk_insert(email_source, DEFAULT_SOURCES)


def downgrade() -> None:
    op.drop_table("processed_email")
    op.drop_table("pdf_password")
    op.drop_table("email_source")
    op.drop_table("gmail_account")
