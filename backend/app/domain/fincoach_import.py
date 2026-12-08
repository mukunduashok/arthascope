"""Learn your categories from a financial-coach CSV export (rows read by `app.parsers.fincoach`).

Each export row is matched to one of our transactions by date and amount (only unambiguous 1:1 matches).
Matched transactions take your category; each merchant remembers the category you used most for it, and
the display name you gave it. Unmatched rows are not imported as transactions (that would duplicate
Gmail-parsed ones); they are only counted.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import CategoryKind, CategorySource
from app.db.models import CashTransaction, Category, Merchant
from app.domain import categorize

_KIND = {
    "Income": CategoryKind.INCOME,
    "Deposit": CategoryKind.INCOME,
    "Transfer": CategoryKind.TRANSFER,
    "Investment": CategoryKind.INVESTMENT,
}


@dataclass(frozen=True, slots=True)
class CoachRow:
    on: date
    amount: Decimal  # to the paisa
    category: str
    merchant: str


def import_rows(session: Session, rows: list[CoachRow]) -> dict[str, int]:
    categories = _ensure_categories(session, {r.category for r in rows if r.category})

    txns = session.scalars(select(CashTransaction).where(CashTransaction.deleted_at.is_(None))).all()
    categorize.link_merchants(session, txns)
    index: defaultdict[tuple[date, Decimal], list[CashTransaction]] = defaultdict(list)
    for t in txns:
        index[(t.occurred_on, t.amount)].append(t)

    stats = {"rows": len(rows), "matched": 0, "ambiguous": 0, "unmatched": 0, "merchants_learned": 0}
    votes: defaultdict[int, list[int]] = defaultdict(list)
    names: defaultdict[int, list[str]] = defaultdict(list)
    used: set[int] = set()
    for row in rows:
        candidates = [t for t in index.get((row.on, row.amount), []) if t.id not in used]
        if len(candidates) != 1:
            stats["ambiguous" if candidates else "unmatched"] += 1
            continue
        txn = candidates[0]
        used.add(txn.id)
        stats["matched"] += 1
        if not row.category:
            continue
        if txn.category_source != CategorySource.USER:
            txn.category_id, txn.category_source = categories[row.category], CategorySource.IMPORT
        if txn.merchant_id:
            votes[txn.merchant_id].append(categories[row.category])
            if row.merchant:
                names[txn.merchant_id].append(row.merchant)

    for merchant in session.scalars(select(Merchant).where(Merchant.id.in_(votes))):
        winner = categorize.majority(votes[merchant.id])
        if winner is not None and merchant.category_id is None:
            merchant.category_id, merchant.category_from = winner, None
            stats["merchants_learned"] += 1
        if (name := categorize.majority(names[merchant.id])) is not None:
            merchant.display_name = name[:200]
    session.flush()
    categorize.refresh(session)  # merchant memory now applies to their other transactions
    return stats


def _ensure_categories(session: Session, wanted: set[str]) -> dict[str, int]:
    existing = {c.name: c.id for c in session.scalars(select(Category).where(Category.parent_id.is_(None)))}
    for name in sorted(wanted - existing.keys()):
        category = Category(name=name[:100], kind=_KIND.get(name, CategoryKind.EXPENSE))
        session.add(category)
        session.flush()
        existing[name] = category.id
    return existing
