"""Groww stocks: holdings statement and order history."""

from collections.abc import Iterable
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics import networth
from app.db.enums import InstrumentKind
from app.db.models import HoldingSnapshot, Instrument, Person
from app.db.models import InvestmentTransaction as Txn
from app.domain import resolve
from app.domain.classify import equity_kind
from app.domain.groww import common
from app.domain.groww.common import BrokerImportError
from app.domain.groww.files import GrowwFile, StockHolding, StockOrder, sign
from app.domain.groww.report import Item, Report, Status, Tally, closed_item
from app.domain.holdings import close_holding, insert_transactions, record_holding

_STOCK_LIKE = {
    InstrumentKind.STOCK,
    InstrumentKind.ETF,
    InstrumentKind.REIT,
    InstrumentKind.INVIT,
    InstrumentKind.BOND,
    InstrumentKind.SGB,
    InstrumentKind.GOVERNMENT_SECURITY,
}


def import_holdings(session: Session, owner: Person, f: GrowwFile) -> Report:
    as_of = common.statement_date(f)
    ref = f"file:groww-holdings-{as_of}"
    account = common.groww_demat(session, owner)
    app = common.app_positions(session, as_of, {account.id})
    instruments = _instruments(session, ((h.isin, h.name) for h in f.stock_holdings))
    tally = Tally()
    listed: set[int] = set()
    for h in f.stock_holdings:
        inst = instruments[h.isin]
        listed.add(inst.id)
        units = Decimal(0) if h.value == 0 else h.units  # a zero-value row is a redeemed line
        before = app.get((account.id, inst.id))
        record_holding(
            session,
            ref,
            account_id=account.id,
            instrument_id=inst.id,
            as_of=as_of,
            units=units,
            price=h.price or None,
            value=h.value,
            cost=h.invested,
            record_price=bool(h.value),
        )
        tally.add(_holding_item(h, before, units))
    gone = {inst_id: p for (_, inst_id), p in app.items() if inst_id not in listed and p.units}
    for inst_id, name, kind in session.execute(
        select(Instrument.id, Instrument.name, Instrument.kind)
        .where(Instrument.id.in_(list(gone)))
        .order_by(Instrument.id)
    ):
        if kind in _STOCK_LIKE:
            close_holding(session, ref, account_id=account.id, instrument_id=inst_id, as_of=as_of)
            tally.add(closed_item(name, gone[inst_id]))
    return tally.report(f)


def _holding_item(h: StockHolding, before: networth.Position | None, units: Decimal) -> Item:
    if before is None:
        status: Status = "added" if units else "matched"
        note = "Not in the app"
    elif common.same_units(before.units, units):
        status, note = "matched", ""
    else:
        status, note = "updated", "Units differ; the statement is used"
    return Item(
        status=status,
        name=h.name,
        isin=h.isin,
        units_file=units,
        value_file=h.value,
        units_app=before.units if before else None,
        value_app=before.value if before else None,
        note=note,
    )


def import_orders(session: Session, owner: Person, f: GrowwFile) -> Report:
    account = common.groww_demat(session, owner)
    last_statement = session.scalar(
        select(func.max(HoldingSnapshot.as_of)).where(HoldingSnapshot.account_id == account.id)
    )
    existing = set(session.scalars(select(Txn.dedupe_key).where(Txn.account_id == account.id)))
    new: dict[str, StockOrder] = {}
    for o in f.stock_orders:
        key = _order_key(o)
        if key not in existing:
            new.setdefault(key, o)
    instruments = _instruments(session, ((o.isin, o.name) for o in new.values()))
    tally = Tally()
    rows = []
    for o in f.stock_orders:
        key = _order_key(o)
        if new.pop(key, None) is None:  # stored before, or the same order twice in this file
            tally.add(_order_item(o, "matched", ""))
            continue
        rows.append(
            common.order_row(
                account_id=account.id,
                instrument_id=instruments[o.isin].id,
                day=o.day,
                side=o.side,
                units=o.units,
                price=o.value / o.units,
                value=o.value,
                name=o.name,
                key=key,
            )
        )
        if last_statement is None or o.day > last_statement:
            tally.add(_order_item(o, "added", "Changes units (after the latest statement)"))
        else:
            tally.add(_order_item(o, "history", "Older trade, stored for history"))
    insert_transactions(session, rows)
    return tally.report(f)


def _order_item(o: StockOrder, status: Status, note: str) -> Item:
    return Item(
        status=status,
        name=o.name,
        isin=o.isin,
        day=o.day,
        units_file=sign(o.side) * o.units,
        value_file=o.value,
        note=note,
    )


def _order_key(o: StockOrder) -> str:
    return f"groww|{o.isin}|{o.side.lower()}|{o.units}|{o.ref}"[:128]


def _instruments(session: Session, lines: Iterable[tuple[str, str]]) -> dict[str, Instrument]:
    """The instrument of each (ISIN, name) line: the known ISINs in one query, then only the new ones are
    created."""
    names: dict[str, str] = {}
    for isin, name in lines:
        names.setdefault(isin, name)
    loaded = {
        i.isin: i for i in session.scalars(select(Instrument).where(Instrument.isin.in_(names))) if i.isin
    }
    for isin, name in names.items():
        kind, asset_class = equity_kind(isin, name)
        inst = resolve.instrument(
            session, isin=isin, amfi_code=None, kind=kind, name=name, asset_class=asset_class, loaded=loaded
        )
        if inst is None:
            raise BrokerImportError(f"A line of the file has no ISIN: {name!r}")
        loaded[isin] = inst
    return loaded
