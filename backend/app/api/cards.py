from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select

from app.analytics import cards
from app.analytics.cards import STATEMENT_DAY_KEY
from app.api.deps import SessionDep, get_or_404
from app.core.time import today_ist
from app.db.enums import AccountKind
from app.db.models import Account

router = APIRouter(prefix="/api/cards", tags=["cards"])


class CycleOut(BaseModel):
    start: date
    end: date  # inclusive
    spent: Decimal
    credits: Decimal
    outstanding: Decimal  # spent less credits: what this cycle added to the bill
    transactions: int
    current: bool


class CardOut(BaseModel):
    id: int
    name: str
    owner_id: int | None
    statement_day: int | None
    cycle: CycleOut | None  # the current one; none until the statement day is set


def _cycle_out(cycle: cards.Cycle, *, current: bool) -> CycleOut:
    return CycleOut(
        start=cycle.start,
        end=cycle.end,
        spent=cycle.spent,
        credits=cycle.credits,
        outstanding=cycle.outstanding,
        transactions=cycle.transactions,
        current=current,
    )


@router.get("")
def list_cards(session: SessionDep, owner_id: int | None = None) -> list[CardOut]:
    """Open credit cards with their current billing cycle."""
    query = select(Account).where(Account.kind == AccountKind.CREDIT_CARD, Account.closed_on.is_(None))
    if owner_id is not None:
        query = query.where(Account.owner_id == owner_id)
    accounts = list(session.scalars(query.order_by(Account.name)))
    days = {a.id: a.details[STATEMENT_DAY_KEY] for a in accounts if STATEMENT_DAY_KEY in a.details}
    current = cards.cycles_of(session, days, today_ist(), count=1)
    return [
        CardOut(
            id=a.id,
            name=a.display_name,
            owner_id=a.owner_id,
            statement_day=days.get(a.id),
            cycle=_cycle_out(current[a.id][0], current=True) if a.id in current else None,
        )
        for a in accounts
    ]


@router.get("/{account_id}/cycles")
def list_cycles(
    account_id: int, session: SessionDep, count: Annotated[int, Query(ge=1, le=36)] = 12
) -> list[CycleOut]:
    """The card's latest billing cycles, the current one first."""
    account = get_or_404(session, Account, account_id, "card")
    day = account.details.get(STATEMENT_DAY_KEY)
    if account.kind != AccountKind.CREDIT_CARD or day is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Set the card's statement day first")
    found = cards.cycles_of(session, {account.id: day}, today_ist(), count=count)[account.id]
    return [_cycle_out(c, current=i == 0) for i, c in enumerate(found)]
