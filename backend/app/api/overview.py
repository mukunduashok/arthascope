from datetime import date
from decimal import Decimal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.analytics.overview import (
    account_overview,
    count_everyday,
    everyday_account_ids,
    save_selection,
    saved_selection,
)
from app.api.deps import SessionDep
from app.core.time import today_ist
from app.db.enums import AccountKind

router = APIRouter(prefix="/api/overview", tags=["overview"])


class OverviewAccountOut(BaseModel):
    id: int
    name: str
    kind: AccountKind
    institution: str | None
    owner_id: int | None
    owner: str | None
    balance: Decimal | None  # null for credit cards and accounts with no balance yet
    balance_as_of: date | None
    month_income: Decimal
    month_spending: Decimal


class OverviewOut(BaseModel):
    month: str
    total_balance: Decimal  # bank accounts, wallets and cash
    month_income: Decimal  # this month, like the totals below, of the accounts shown only
    month_spending: Decimal
    savings_rate_pct: Decimal | None
    customised: bool  # the user picked the accounts; otherwise every everyday account shows
    hidden_accounts: int  # everyday accounts (of this profile) left out by that choice
    accounts: list[OverviewAccountOut]


class OverviewSelection(BaseModel):
    account_ids: list[int] | None  # null: show every everyday account


@router.get("")
def overview(session: SessionDep, owner_id: int | None = None) -> OverviewOut:
    """The user's chosen accounts (every bank account, credit card, wallet and cash account until they
    choose) with balances and this month's income and spending, of everyone or of one person (`owner_id`).
    The totals cover the accounts shown. Investments are not included (see `/api/networth`)."""
    today = today_ist()
    selected = saved_selection(session)
    accounts = account_overview(session, today, owner_id=owner_id, account_ids=selected)
    income = sum((a.month_income for a in accounts), Decimal(0))
    spending = sum((a.month_spending for a in accounts), Decimal(0))
    return OverviewOut(
        month=today.strftime("%Y-%m"),
        total_balance=sum((a.balance for a in accounts if a.balance is not None), Decimal(0)),
        month_income=income,
        month_spending=spending,
        savings_rate_pct=((income - spending) * 100 / income).quantize(Decimal("0.1"))
        if income > 0
        else None,
        customised=selected is not None,
        hidden_accounts=count_everyday(session, owner_id) - len(accounts),
        accounts=[OverviewAccountOut.model_validate(a, from_attributes=True) for a in accounts],
    )


@router.get("/accounts")
def get_selection(session: SessionDep) -> OverviewSelection:
    return OverviewSelection(account_ids=saved_selection(session))


@router.put("/accounts")
def set_selection(body: OverviewSelection, session: SessionDep) -> OverviewSelection:
    """Choose which accounts the overview shows and totals; null forgets the choice (back to all)."""
    if body.account_ids is not None and not set(body.account_ids) <= everyday_account_ids(session):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Only open bank, card, wallet and cash accounts can be chosen",
        )
    save_selection(session, body.account_ids)
    session.commit()
    return OverviewSelection(account_ids=saved_selection(session))
