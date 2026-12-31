"""Transaction search and its totals: one filter shared by the list and the summary."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import ColumnElement, Select, case, func, or_, select
from sqlalchemy.orm import Session

from app.db.enums import CategoryKind
from app.db.models import Account, CashTransaction, CashTransactionTag, Category, Merchant, Tag

_MOVED_KINDS = (CategoryKind.TRANSFER, CategoryKind.INVESTMENT)


@dataclass(frozen=True, slots=True)
class Filter:
    uncategorised: bool = False
    category_id: int | None = None
    account_id: int | None = None
    owner_id: int | None = None
    since: date | None = None
    until: date | None = None
    tag_id: int | None = None
    untagged: bool = False
    q: str | None = None  # words to find; all must match


@dataclass(frozen=True, slots=True)
class Row:
    txn: CashTransaction
    account: Account
    merchant: str | None
    category: str | None
    tags: list[Tag]  # by name


@dataclass(frozen=True, slots=True)
class Summary:
    transactions: int
    money_in: Decimal
    money_out: Decimal  # positive
    moved: Decimal  # transfers, investments and ones marked not counted (both directions), positive

    @property
    def net(self) -> Decimal:
        return self.money_in - self.money_out


def _as_amount(word: str) -> Decimal | None:
    """The word as a rupee amount ("1,500", "99.5"), if it is one."""
    try:
        number = Decimal(word.replace(",", ""))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _tagged(*conditions: ColumnElement[bool]) -> ColumnElement[bool]:
    """Whether the transaction of the enclosing query carries a tag (one meeting the conditions)."""
    return (
        select(Tag.id)
        .join(CashTransactionTag, CashTransactionTag.tag_id == Tag.id)
        .where(CashTransactionTag.cash_transaction_id == CashTransaction.id, *conditions)
        .exists()
    )


def _matching(query: Select[Any], f: Filter) -> Select[Any]:
    """Restrict a query over transactions joined with Account, Merchant and Category to the filter."""
    query = query.where(CashTransaction.deleted_at.is_(None))
    if f.uncategorised:
        query = query.where(CashTransaction.category_id.is_(None))
    if f.category_id is not None:
        query = query.where(CashTransaction.category_id == f.category_id)
    if f.account_id is not None:
        query = query.where(CashTransaction.account_id == f.account_id)
    if f.owner_id is not None:
        query = query.where(Account.owner_id == f.owner_id)
    if f.since:
        query = query.where(CashTransaction.occurred_on >= f.since)
    if f.until:
        query = query.where(CashTransaction.occurred_on <= f.until)
    if f.tag_id is not None:
        query = query.where(_tagged(Tag.id == f.tag_id))
    if f.untagged:
        query = query.where(~_tagged())
    for word in (f.q or "").split():
        matches = [
            column.icontains(word, autoescape=True)
            for column in (
                CashTransaction.description,
                CashTransaction.counterparty,
                CashTransaction.counterparty_vpa,
                CashTransaction.notes,
                Merchant.display_name,
                Category.name,
            )
        ]
        if tag_word := word.lstrip("#"):  # "#munnar" finds the tag as well as "munnar" does
            matches.append(_tagged(Tag.name.icontains(tag_word, autoescape=True)))
        if (number := _as_amount(word)) is not None:
            matches.append(func.abs(CashTransaction.amount) == number)
        query = query.where(or_(*matches))
    return query


_JOINED = (
    select(CashTransaction)
    .join(Account, CashTransaction.account_id == Account.id)
    .outerjoin(Merchant, CashTransaction.merchant_id == Merchant.id)
    .outerjoin(Category, CashTransaction.category_id == Category.id)
)


def search(session: Session, f: Filter, *, limit: int, offset: int = 0) -> list[Row]:
    """The matching transactions, newest first; within a day by time, those without one last."""
    query = _matching(_JOINED.add_columns(Account, Merchant.display_name, Category.name), f)
    found = session.execute(
        query.order_by(
            CashTransaction.occurred_on.desc(),
            CashTransaction.occurred_at.desc().nulls_last(),
            CashTransaction.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    ).all()
    tags: dict[int, list[Tag]] = {txn.id: [] for txn, *_ in found}
    for txn_id, tag in session.execute(
        select(CashTransactionTag.cash_transaction_id, Tag)
        .join(Tag, Tag.id == CashTransactionTag.tag_id)
        .where(CashTransactionTag.cash_transaction_id.in_(tags))
        .order_by(func.lower(Tag.name))
    ):
        tags[txn_id].append(tag)
    return [Row(txn, account, merchant, category, tags[txn.id]) for txn, account, merchant, category in found]


def summarise(session: Session, f: Filter) -> Summary:
    """Totals over everything the filter matches (all history when it is empty), not only one page."""
    amount = CashTransaction.amount
    moved = or_(
        CashTransaction.counter_account_id.isnot(None),
        Category.kind.in_(_MOVED_KINDS),
        CashTransaction.exclude_from_reports.is_(True),
    )
    zero = Decimal(0)
    query = _matching(
        _JOINED.with_only_columns(
            func.count(),
            func.coalesce(func.sum(case((amount > 0, amount), else_=zero)), zero),
            func.coalesce(func.sum(case((amount < 0, -amount), else_=zero)), zero),
            func.coalesce(func.sum(case((moved, func.abs(amount)), else_=zero)), zero),
        ),
        f,
    )
    count, money_in, money_out, moved_total = session.execute(query).one()
    return Summary(transactions=count, money_in=money_in, money_out=money_out, moved=moved_total)
