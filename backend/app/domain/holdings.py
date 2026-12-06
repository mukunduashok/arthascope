"""Writes shared by every importer that stores holdings (statements, broker exports)."""

import hashlib
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.base import Source, source_of
from app.db.models import HoldingSnapshot, InvestmentTransaction, Price


def upsert_snapshot(
    s: Session,
    source_ref: str,
    *,
    account_id: int,
    instrument_id: int,
    as_of: date,
    units: Decimal | None,
    price: Decimal | None,
    value: Decimal,
    cost: Decimal | None,
) -> None:
    stmt = insert(HoldingSnapshot).values(
        account_id=account_id,
        instrument_id=instrument_id,
        as_of=as_of,
        units=units,
        price=price,
        value=value,
        cost=cost,
        source=source_of(source_ref),
        source_ref=source_ref,
    )
    s.execute(
        stmt.on_conflict_do_update(
            index_elements=["account_id", "instrument_id", "as_of"],
            set_={c: stmt.excluded[c] for c in ("units", "price", "value", "cost", "source_ref")},
        )
    )


def insert_prices(s: Session, prices: Mapping[tuple[int, date], Decimal | None]) -> None:
    """Store (instrument id, date) -> price quotes; zero or missing prices are not quotes."""
    rows = [
        {"instrument_id": instrument_id, "price_date": on, "price": price, "source": Source.FILE}
        for (instrument_id, on), price in prices.items()
        if price
    ]
    if rows:
        s.execute(insert(Price).values(rows).on_conflict_do_nothing())


def record_holding(
    s: Session,
    source_ref: str,
    *,
    account_id: int,
    instrument_id: int,
    as_of: date,
    units: Decimal | None,
    price: Decimal | None,
    value: Decimal,
    cost: Decimal | None = None,
    record_price: bool = True,
) -> None:
    """A holding as a statement states it: the snapshot, and its price as a quote (`record_price=False` for
    a line whose price is not a market quote, e.g. a redeemed holding with zero value)."""
    upsert_snapshot(
        s,
        source_ref,
        account_id=account_id,
        instrument_id=instrument_id,
        as_of=as_of,
        units=units,
        price=price,
        value=value,
        cost=cost,
    )
    if record_price:
        insert_prices(s, {(instrument_id, as_of): price})


def close_holding(s: Session, source_ref: str, *, account_id: int, instrument_id: int, as_of: date) -> None:
    """Zero units from `as_of` on: sold, redeemed or matured, so no longer valued."""
    upsert_snapshot(
        s,
        source_ref,
        account_id=account_id,
        instrument_id=instrument_id,
        as_of=as_of,
        units=Decimal(0),
        price=None,
        value=Decimal(0),
        cost=None,
    )


def dedupe_keys(prefix: str, bases: Iterable[str]) -> list[str]:
    """One stable key per row of a statement. Identical rows (e.g. two stamp-duty lines on a day) are told
    apart by their occurrence number, so re-importing the statement yields the same keys."""
    seen: Counter[str] = Counter()
    keys = []
    for base in bases:
        seen[base] += 1
        keys.append(f"{prefix}:" + hashlib.sha256(f"{base}|{seen[base]}".encode()).hexdigest()[:40])
    return keys


def insert_transactions(s: Session, rows: list[dict[str, object]]) -> None:
    """Existing rows (including ones you edited or deleted) are left alone."""
    if rows:
        s.execute(insert(InvestmentTransaction).values(rows).on_conflict_do_nothing())
