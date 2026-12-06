import logging
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select

from app.analytics.networth import HoldingType, ValuationBusy, net_worth, rebuild_busy, rebuild_history
from app.api.deps import SessionDep
from app.core.time import today_ist
from app.db.enums import AccountKind, AssetClass
from app.db.models import Account, Valuation
from app.db.session import get_session_factory

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/networth", tags=["networth"])


class HoldingOut(BaseModel):
    account_id: int
    account: str
    account_kind: AccountKind
    owner_id: int | None
    owner: str | None
    instrument_id: int | None  # with account_id, identifies the holding
    instrument: str | None
    type: HoldingType  # what it is: bank_accounts, mutual_funds, stocks, etfs, bonds, nps, ...
    asset_class: AssetClass  # what it is exposed to: equity, debt, gold, cash, ...
    units: Decimal | None
    price: Decimal | None
    value_date: date | None
    maturity_date: date | None  # bonds and other instruments that mature
    value: Decimal


class OwnerTotalOut(BaseModel):
    owner_id: int | None  # null: accounts that have no owner yet
    owner: str | None
    value: Decimal


class NetWorthOut(BaseModel):
    as_of: date
    total: Decimal
    by_asset_class: dict[AssetClass, Decimal]
    by_type: dict[HoldingType, Decimal]
    by_account_kind: dict[AccountKind, Decimal]
    by_owner: list[OwnerTotalOut]
    holdings: list[HoldingOut]


class HistoryPoint(BaseModel):
    as_of: date
    total: Decimal


@router.get("")
def networth(session: SessionDep, as_of: date | None = None, owner_id: int | None = None) -> NetWorthOut:
    """Live valuation for a date (default: today in India), of everything or of one person's accounts
    (`owner_id`). Largest holdings first."""
    return NetWorthOut.model_validate(
        net_worth(session, as_of or today_ist(), owner_id=owner_id), from_attributes=True
    )


@router.get("/history")
def history(
    session: SessionDep,
    since: Annotated[date | None, Query(description="first day (inclusive)")] = None,
    owner_id: int | None = None,
) -> list[HistoryPoint]:
    """Daily totals from stored valuations (written by the worker each evening); `owner_id` limits them to
    one person's accounts."""
    query = (
        select(Valuation.as_of, func.sum(Valuation.value)).group_by(Valuation.as_of).order_by(Valuation.as_of)
    )
    if owner_id is not None:
        query = query.join(Account, Valuation.account_id == Account.id).where(Account.owner_id == owner_id)
    if since:
        query = query.where(Valuation.as_of >= since)
    return [HistoryPoint(as_of=d, total=t) for d, t in session.execute(query)]


def _rebuild_in_background(full: bool) -> None:
    try:
        with get_session_factory()() as session:
            days = rebuild_history(session, today_ist(), only_missing=not full)
            session.commit()
        log.info("History rebuilt: %d day(s) written", days)
    except ValuationBusy:
        log.info("History rebuild skipped: valuations are being written elsewhere")
    except Exception:
        log.exception("History rebuild failed")


@router.post("/history/rebuild", status_code=status.HTTP_202_ACCEPTED)
def rebuild(session: SessionDep, background: BackgroundTasks, full: bool = False) -> dict[str, str]:
    """Fill the history with a point every Monday since the first statement or balance. `full` recomputes
    stored days too (after fixing data, e.g. merging accounts). Runs in the background: a long history
    takes a while, so check `/history` for the result."""
    if rebuild_busy(session):
        raise HTTPException(status.HTTP_409_CONFLICT, "A rebuild is already running")
    background.add_task(_rebuild_in_background, full)
    return {"status": "started"}
