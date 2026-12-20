from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.analytics import spending
from app.api.deps import SessionDep
from app.core.time import today_ist

router = APIRouter(prefix="/api/spending", tags=["reports"])


class CategoryTotal(BaseModel):
    category_id: int | None
    category: str | None  # null: uncategorised
    amount: Decimal
    count: int


class LeftOut(BaseModel):
    """Real money, but not income or spending."""

    own_transfers: Decimal = Decimal(0)  # between your household's accounts, each move counted once
    card_payments: Decimal = Decimal(0)  # credit card bills
    sent_to_others: Decimal = Decimal(0)
    received_from_others: Decimal = Decimal(0)
    invested_net: Decimal = Decimal(0)  # into investments, minus what came back


class SpendingSummary(BaseModel):
    month: str
    income: Decimal
    spending: Decimal
    net: Decimal
    savings_rate_pct: Decimal | None
    spending_by_category: list[CategoryTotal]
    income_by_category: list[CategoryTotal]
    left_out: LeftOut


class MonthTotals(BaseModel):
    month: str
    income: Decimal
    spending: Decimal
    net: Decimal


@router.get("/summary")
def spending_summary(
    session: SessionDep,
    month: Annotated[str, Query(pattern=r"^\d{4}-\d{2}$", examples=["2026-11"])],
    owner_id: int | None = None,
) -> SpendingSummary:
    """Income and spending for a month. Transfers between your accounts and investment cash flows are left
    out; refunds reduce the category they belong to; card spends count when made (bill payments don't).
    `owner_id` limits it to one person's accounts."""
    s = spending.month_summary(session, date.fromisoformat(f"{month}-01"), owner_id)
    return SpendingSummary(
        month=month,
        income=s.income,
        spending=s.spending,
        net=s.net,
        savings_rate_pct=s.savings_rate_pct,
        spending_by_category=[
            CategoryTotal.model_validate(c, from_attributes=True) for c in s.spending_by_category
        ],
        income_by_category=[
            CategoryTotal.model_validate(c, from_attributes=True) for c in s.income_by_category
        ],
        left_out=LeftOut(**s.left_out),
    )


@router.get("/trend")
def spending_trend(
    session: SessionDep, months: Annotated[int, Query(ge=1, le=60)] = 12, owner_id: int | None = None
) -> list[MonthTotals]:
    """Income and spending per month for the last `months` months (current month last), counted the same
    way as the monthly summary (`owner_id`: one person's accounts only)."""
    totals = spending.monthly_totals(session, today_ist(), months, owner_id)
    return [
        MonthTotals(month=m.strftime("%Y-%m"), income=inc, spending=out, net=inc - out)
        for m, (inc, out) in totals.items()
    ]


class CategoryChange(BaseModel):
    category_id: int | None
    category: str | None  # null: uncategorised
    amount: Decimal
    baseline: Decimal  # monthly average over the baseline months; 0 when there is no comparison


class SpendingInsight(BaseModel):
    month: str
    spending: Decimal
    baseline: Decimal | None  # null: not enough history to compare
    baseline_start: str  # first baseline month; the baseline runs up to `month`
    categories: list[CategoryChange]  # biggest rise first


@router.get("/insight")
def spending_insight(session: SessionDep, owner_id: int | None = None) -> SpendingInsight:
    """Spending in the last completed month against the monthly average of the three before it, counted like
    the monthly summary. No comparison until there is history from before those three months."""
    s = spending.month_insight(session, today_ist(), owner_id)
    return SpendingInsight(
        month=s.month.strftime("%Y-%m"),
        spending=s.spending,
        baseline=s.baseline,
        baseline_start=s.baseline_start.strftime("%Y-%m"),
        categories=[CategoryChange.model_validate(c, from_attributes=True) for c in s.categories],
    )
