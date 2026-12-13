from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import SessionDep, get_or_404
from app.db.enums import CategoryKind, CategorySource, PaymentMethod
from app.db.models import Account, CashTransaction, Category, Merchant
from app.domain import categorize, transactions, transfers

router = APIRouter(prefix="/api", tags=["transactions"])

_MOVED_KINDS = (CategoryKind.TRANSFER, CategoryKind.INVESTMENT)


class CategoryOut(BaseModel):
    id: int
    name: str
    kind: CategoryKind
    transactions: int


class TransactionOut(BaseModel):
    id: int
    occurred_on: date
    amount: Decimal
    description: str
    account_id: int
    account: str  # its nickname when it has one
    merchant: str | None
    category: str | None
    category_source: CategorySource | None
    payment_method: PaymentMethod | None
    notes: str | None
    excluded: bool  # you marked it "not an expense" / "not income": reports leave it out


class TransactionFilter(BaseModel):
    uncategorised: bool = False
    category_id: int | None = None
    account_id: int | None = None
    owner_id: int | None = None
    since: date | None = None
    until: date | None = None
    q: str | None = Field(default=None, max_length=100, description="Words to find; all must match")


class TransactionSummary(BaseModel):
    """Totals over every transaction matching the filters, not only the page being shown."""

    transactions: int
    money_in: Decimal
    money_out: Decimal  # positive
    net: Decimal
    moved: Decimal  # transfers, investments and ones you marked as not counted (both directions), positive


class NotesIn(BaseModel):
    notes: str | None = Field(max_length=1000)

    @field_validator("notes")
    @classmethod
    def _blank_is_none(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class ExcludedIn(BaseModel):
    excluded: bool


class MerchantNameIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)

    @field_validator("name")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Name must not be blank")
        return v


class MerchantNameOut(BaseModel):
    name: str
    transactions: int  # how many transactions now show this name


class CategoryIn(BaseModel):
    category_id: int | None
    scope: categorize.CategoryScope = categorize.CategoryScope.THIS


@router.get("/categories")
def list_categories(session: SessionDep, owner_id: int | None = None) -> list[CategoryOut]:
    """Categories with their transaction counts (of one person's accounts when `owner_id` is given)."""
    counted = select(CashTransaction.category_id, func.count()).where(CashTransaction.deleted_at.is_(None))
    if owner_id is not None:
        counted = counted.join(Account, CashTransaction.account_id == Account.id).where(
            Account.owner_id == owner_id
        )
    counts: dict[int | None, int] = {
        cid: n for cid, n in session.execute(counted.group_by(CashTransaction.category_id))
    }
    return [
        CategoryOut(id=c.id, name=c.name, kind=c.kind, transactions=counts.get(c.id, 0))
        for c in session.scalars(select(Category).order_by(Category.name))
    ]


def _as_amount(word: str) -> Decimal | None:
    """The word as a rupee amount ("1,500", "99.5"), if it is one."""
    try:
        number = Decimal(word.replace(",", ""))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _matching(query: Select[Any], f: TransactionFilter) -> Select[Any]:
    """Restrict a query over transactions joined with Account, Merchant and Category to the filters."""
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


@router.get("/transactions")
def list_transactions(
    session: SessionDep,
    filters: Annotated[TransactionFilter, Query()],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TransactionOut]:
    query = _matching(_JOINED.add_columns(Account, Merchant.display_name, Category.name), filters)
    rows = session.execute(
        query.order_by(CashTransaction.occurred_on.desc(), CashTransaction.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [
        TransactionOut(
            id=t.id,
            occurred_on=t.occurred_on,
            amount=t.amount,
            description=t.description,
            account_id=account.id,
            account=account.display_name,
            merchant=merchant,
            category=category,
            category_source=t.category_source,
            payment_method=t.payment_method,
            notes=t.notes,
            excluded=t.exclude_from_reports,
        )
        for t, account, merchant, category in rows
    ]


@router.get("/transactions/summary")
def summarise_transactions(
    session: SessionDep, filters: Annotated[TransactionFilter, Query()]
) -> TransactionSummary:
    """Money in, money out and net of everything the filters match (all history when there are none)."""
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
        filters,
    )
    count, money_in, money_out, moved_total = session.execute(query).one()
    return TransactionSummary(
        transactions=count,
        money_in=money_in,
        money_out=money_out,
        net=money_in - money_out,
        moved=moved_total,
    )


def _live_transaction(session: Session, txn_id: int) -> CashTransaction:
    txn = get_or_404(session, CashTransaction, txn_id, "transaction")
    if txn.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown transaction")
    return txn


@router.delete("/transactions/{txn_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(txn_id: int, session: SessionDep) -> None:
    """Remove a transaction from every list and report. Syncing or re-importing the same email or file does
    not bring it back."""
    transactions.delete_transaction(session, _live_transaction(session, txn_id))
    session.commit()


@router.put("/transactions/{txn_id}/excluded")
def set_excluded(txn_id: int, body: ExcludedIn, session: SessionDep) -> ExcludedIn:
    """Mark a transaction "not an expense" (a debit) or "not income" (a credit), e.g. the purchase of a
    voucher whose spending is counted when you use it. Income and spending reports leave it out; it still
    shows in lists, account and card totals."""
    txn = _live_transaction(session, txn_id)
    txn.exclude_from_reports = body.excluded
    session.commit()
    return ExcludedIn(excluded=txn.exclude_from_reports)


@router.put("/transactions/{txn_id}/notes")
def set_notes(txn_id: int, body: NotesIn, session: SessionDep) -> NotesIn:
    """Your note on a transaction; empty or null removes it. Re-reading the email never overwrites it."""
    txn = _live_transaction(session, txn_id)
    txn.notes = body.notes
    session.commit()
    return NotesIn(notes=txn.notes)


@router.put("/transactions/{txn_id}/merchant")
def set_merchant_name(txn_id: int, body: MerchantNameIn, session: SessionDep) -> MerchantNameOut:
    """Your name for who this transaction was with, e.g. instead of "UPI to ******0000@ybl". It is the
    merchant's name, so every transaction of that merchant shows it, and so do future ones."""
    txn = _live_transaction(session, txn_id)
    count = categorize.rename_merchant(session, txn, body.name)
    session.commit()
    return MerchantNameOut(name=body.name, transactions=count)


@router.put("/transactions/{txn_id}/category")
def set_category(txn_id: int, body: CategoryIn, session: SessionDep) -> dict[str, int]:
    """Your category for a transaction. `scope` extends it to the merchant's other transactions: `this`
    (none), `past` (earlier ones), `future` (later and new ones; the merchant remembers it from this date)
    or `all`.
    Ones you set yourself are never changed."""
    txn = _live_transaction(session, txn_id)
    if body.category_id is not None and session.get(Category, body.category_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown category")
    changed = categorize.set_category(session, txn, body.category_id, scope=body.scope)
    session.commit()
    return {"other_transactions_updated": changed}


@router.post("/categories/refresh")
def refresh(session: SessionDep) -> dict[str, int]:
    """Re-run merchant linking, rules and transfer detection over all history (a sync only looks at new
    transactions)."""
    stats = categorize.refresh(session)
    found = transfers.detect(session)
    session.commit()
    return {
        "merchants_linked": stats.merchants_linked,
        "categorised": stats.categorised,
        "left": stats.uncategorised,
        "investment_links": found.investments,
        "transfers": found.named_accounts + found.card_bills + found.pairs,
    }
