"""Regular payments and income you entered by hand or from a transaction (`analytics/recurring.py`)."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, status
from pydantic import AfterValidator, BaseModel, Field, StringConstraints
from sqlalchemy.orm import Session

from app.analytics import recurring
from app.api.deps import SessionDep, get_or_404
from app.core.time import today_ist
from app.db.enums import Frequency, RecurringKind
from app.db.models import Category, RecurringItem

router = APIRouter(prefix="/api/recurring", tags=["recurring"])

FrequencyIn = Literal["weekly", "monthly", "quarterly", "half_yearly", "yearly"]


def _not_zero(amount: Decimal) -> Decimal:
    if amount == 0:
        raise ValueError("an amount is needed: below zero for a payment, above for income")
    return amount


class RecurringIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    # below zero for a payment, above for income
    amount: Annotated[Decimal, Field(max_digits=18, decimal_places=2), AfterValidator(_not_zero)]
    frequency: FrequencyIn
    due_on: date  # any due date, past or future; the next one follows from the frequency
    category_id: int | None = None


class RecurringOut(BaseModel):
    id: int
    name: str
    category_id: int | None
    category: str | None
    amount: Decimal
    frequency: FrequencyIn
    due_on: date  # next due date, today or later
    days_until: int
    per_month: Decimal
    due_soon: Decimal  # total due in the next 30 days


class RecurringList(BaseModel):
    entries: list[RecurringOut]  # by next due date
    monthly_out: Decimal  # payments per month, as a positive amount
    monthly_in: Decimal
    due_soon_out: Decimal  # payments due in the next 30 days, as a positive amount
    due_soon_in: Decimal


def _save(session: Session, item: RecurringItem, body: RecurringIn) -> RecurringOut:
    category = None
    if body.category_id is not None:
        category = get_or_404(session, Category, body.category_id, "category")
    item.name, item.amount, item.next_due_on = body.name, body.amount, body.due_on
    item.frequency, item.category_id = Frequency(body.frequency), body.category_id
    session.add(item)
    session.commit()
    entry = recurring.entry(item, category.name if category else None, today_ist())
    return RecurringOut.model_validate(entry, from_attributes=True)


@router.get("")
def list_recurring(session: SessionDep) -> RecurringList:
    """Every entry with its next due date, and the totals per month and due in the next 30 days. Entries have
    no account, so they are the same for every profile."""
    report = recurring.recurring_report(session, today_ist())
    return RecurringList.model_validate(report, from_attributes=True)


@router.post("", status_code=status.HTTP_201_CREATED)
def add_recurring(body: RecurringIn, session: SessionDep) -> RecurringOut:
    return _save(session, RecurringItem(kind=RecurringKind.OTHER), body)


@router.put("/{item_id}")
def update_recurring(item_id: int, body: RecurringIn, session: SessionDep) -> RecurringOut:
    return _save(session, get_or_404(session, RecurringItem, item_id, "regular payment"), body)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_recurring(item_id: int, session: SessionDep) -> None:
    """For a payment that has ended."""
    session.delete(get_or_404(session, RecurringItem, item_id, "regular payment"))
    session.commit()
