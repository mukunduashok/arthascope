"""Regular payments and income you entered by hand or from a transaction (`analytics/recurring.py`)."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import AfterValidator, BaseModel, Field, StringConstraints
from sqlalchemy.orm import Session

from app.analytics import recurring
from app.api.deps import SessionDep, get_or_404
from app.core.time import today_ist
from app.db.enums import Frequency, RecurringKind
from app.db.models import Category, RecurringItem
from app.domain import recurring as schedule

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
    due_on: date  # the next due date not yet paid; a past one shows as overdue until marked done
    category_id: int | None = None


class RecurringOut(BaseModel):
    id: int
    name: str
    category_id: int | None
    category: str | None
    amount: Decimal
    frequency: FrequencyIn
    due_on: date  # next unpaid due date
    days_until: int  # below zero when overdue
    per_month: Decimal
    due_soon: Decimal  # total of its unpaid due dates up to 30 days from today, overdue ones included


class RecurringList(BaseModel):
    entries: list[RecurringOut]  # by next due date
    monthly_out: Decimal  # payments per month, as a positive amount
    monthly_in: Decimal
    # Unpaid due dates (overdue ones included) up to 30 days from today, the end of this month and the end
    # of this year; payments as positive amounts.
    due_soon_out: Decimal
    due_soon_in: Decimal
    pending_month_out: Decimal
    pending_month_in: Decimal
    pending_year_out: Decimal
    pending_year_in: Decimal


def _save(session: Session, item: RecurringItem, body: RecurringIn) -> RecurringOut:
    if body.category_id is not None:
        get_or_404(session, Category, body.category_id, "category")
    item.name, item.amount, item.category_id = body.name, body.amount, body.category_id
    schedule.set_schedule(item, frequency=Frequency(body.frequency), due_on=body.due_on)
    session.add(item)
    session.commit()
    return _out(session, item)


def _out(session: Session, item: RecurringItem) -> RecurringOut:
    category = session.get(Category, item.category_id) if item.category_id is not None else None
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


@router.post("/{item_id}/done")
def mark_done(item_id: int, session: SessionDep) -> RecurringOut:
    """The next unpaid due date is paid; the one after it becomes due."""
    item = get_or_404(session, RecurringItem, item_id, "regular payment")
    schedule.mark_done(item)
    session.commit()
    return _out(session, item)


@router.delete("/{item_id}/done")
def undo_done(item_id: int, session: SessionDep) -> RecurringOut:
    """Undo the last "done": the due date before the next unpaid one is due again."""
    item = get_or_404(session, RecurringItem, item_id, "regular payment")
    if not schedule.undo_done(item):
        raise HTTPException(status.HTTP_409_CONFLICT, "Nothing to undo: no due date was marked done")
    session.commit()
    return _out(session, item)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_recurring(item_id: int, session: SessionDep) -> None:
    """For a payment that has ended."""
    session.delete(get_or_404(session, RecurringItem, item_id, "regular payment"))
    session.commit()
