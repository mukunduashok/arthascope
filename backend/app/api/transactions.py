from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics import export
from app.analytics import transactions as listing
from app.api.deps import SessionDep, get_or_404
from app.api.tags import TagRef
from app.db.enums import CategoryKind, CategorySource, PaymentMethod
from app.db.models import Account, CashTransaction, Category
from app.domain import categorize, tags, transactions, transfers

router = APIRouter(prefix="/api", tags=["transactions"])


class CategoryOut(BaseModel):
    id: int
    name: str
    kind: CategoryKind
    transactions: int


class TransactionOut(BaseModel):
    id: int
    occurred_on: date
    # The time in the bank's alert, else when its email arrived (only if on that day); null when unknown.
    occurred_at: datetime | None
    amount: Decimal
    description: str
    account_id: int
    account: str  # its nickname when it has one
    merchant: str | None
    category: str | None
    category_source: CategorySource | None
    payment_method: PaymentMethod | None
    notes: str | None
    tags: list[TagRef]  # by name
    excluded: bool  # you marked it "not an expense" / "not income": reports leave it out


class TransactionFilter(BaseModel):
    uncategorised: bool = False
    category_id: int | None = None
    account_id: int | None = None
    owner_id: int | None = None
    since: date | None = None
    until: date | None = None
    tag_id: int | None = None
    untagged: bool = False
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


class TagsIn(BaseModel):
    tag_ids: list[int] = Field(max_length=tags.MAX_PER_TRANSACTION)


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


@router.get("/transactions")
def list_transactions(
    session: SessionDep,
    filters: Annotated[TransactionFilter, Query()],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[TransactionOut]:
    rows = listing.search(session, listing.Filter(**filters.model_dump()), limit=limit, offset=offset)
    return [
        TransactionOut(
            id=r.txn.id,
            occurred_on=r.txn.occurred_on,
            occurred_at=r.txn.occurred_at,
            amount=r.txn.amount,
            description=r.txn.description,
            account_id=r.account.id,
            account=r.account.display_name,
            merchant=r.merchant,
            category=r.category,
            category_source=r.txn.category_source,
            payment_method=r.txn.payment_method,
            notes=r.txn.notes,
            tags=[TagRef(id=tag.id, name=tag.name) for tag in r.tags],
            excluded=r.txn.exclude_from_reports,
        )
        for r in rows
    ]


@router.get("/transactions/summary")
def summarise_transactions(
    session: SessionDep, filters: Annotated[TransactionFilter, Query()]
) -> TransactionSummary:
    """Money in, money out and net of everything the filters match (all history when there are none)."""
    s = listing.summarise(session, listing.Filter(**filters.model_dump()))
    return TransactionSummary(
        transactions=s.transactions, money_in=s.money_in, money_out=s.money_out, net=s.net, moved=s.moved
    )


_EXPORT_TYPES = {
    export.Format.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    export.Format.PDF: "application/pdf",
}


def _export_name(filters: TransactionFilter, fmt: export.Format) -> str:
    """arthascope-transactions-2026-12-02-to-2026-12-31.xlsx; "all" when no dates are set."""
    days = [d.isoformat() if d else "" for d in (filters.since, filters.until)]
    period = {
        (True, True): "{0}-to-{1}",
        (True, False): "from-{0}",
        (False, True): "until-{1}",
        (False, False): "all",
    }[bool(filters.since), bool(filters.until)].format(*days)
    return f"arthascope-transactions-{period}.{fmt}"


@router.get(
    "/transactions/export",
    response_class=Response,
    responses={200: {"content": {media: {} for media in _EXPORT_TYPES.values()}}},
)
def export_transactions(
    session: SessionDep, filters: Annotated[TransactionFilter, Query()], format: export.Format
) -> Response:
    """Every transaction the filters match (not one page), as an Excel workbook or a PDF, with the filters
    and totals on top. Too many for the format (PDF 2,000, Excel 50,000) is refused (422), never cut short."""
    try:
        content = export.build(session, listing.Filter(**filters.model_dump()), format)
    except export.TooManyRowsError as e:
        other = " or export to Excel" if format is export.Format.PDF else ""
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{e.found:,} transactions match and a {format.upper()} file holds at most {e.limit:,}: "
            f"narrow the filters{other}",
        ) from None
    return Response(
        content,
        media_type=_EXPORT_TYPES[format],
        headers={"Content-Disposition": f'attachment; filename="{_export_name(filters, format)}"'},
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


@router.put("/transactions/{txn_id}/tags")
def set_tags(txn_id: int, body: TagsIn, session: SessionDep) -> list[TagRef]:
    """Replace a transaction's tags (an empty list removes them all). Re-reading the email keeps them."""
    txn = _live_transaction(session, txn_id)
    try:
        chosen = tags.set_tags(session, txn, body.tag_ids)
    except tags.UnknownTagError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown tag") from None
    session.commit()
    return [TagRef(id=tag.id, name=tag.name) for tag in chosen]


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
