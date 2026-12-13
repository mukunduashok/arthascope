"""Removing a cash transaction."""

from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.db.models import CashTransaction, InvestmentTransaction


def delete_transaction(session: Session, txn: CashTransaction) -> None:
    """Soft delete: the row stays, so a sync or re-import of the same email or file does not bring it back.
    Investments matched to it are freed to match another debit. Caller commits."""
    txn.deleted_at = datetime.now(UTC)
    session.execute(
        update(InvestmentTransaction)
        .where(InvestmentTransaction.cash_transaction_id == txn.id)
        .values(cash_transaction_id=None)
    )
    session.flush()
