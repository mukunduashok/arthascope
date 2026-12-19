"""Groww mutual funds: holdings statement and order history. Funds carry no ISIN; they are matched to the
funds of the person's folios by name."""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics import networth
from app.db.models import Account, HoldingSnapshot, Instrument, Person
from app.db.models import InvestmentTransaction as Txn
from app.domain.groww import common
from app.domain.groww.files import FundHolding, FundOrder, GrowwFile, sign
from app.domain.groww.report import Item, Report, Status, Tally, closed_item
from app.domain.holdings import close_holding, insert_transactions, record_holding

_ORDER_UNITS_TOLERANCE = Decimal("0.01")
_ORDER_DATE_SLACK_DAYS = 3
_NAME_NOISE = {"direct", "plan", "growth", "option", "regular", "idcw", "the", "scheme", "fund"}


def _tokens(name: str) -> frozenset[str]:
    text = name.lower().replace("&", " and ")
    text = re.sub(r"fund of funds?", "fof", text)
    return frozenset(t for t in re.findall(r"[a-z0-9+]+", text) if t not in _NAME_NOISE)


def best_match(name: str, candidates: dict[int, str]) -> int | None:
    """The one candidate whose name is (nearly) the same as `name`; None if there is none or a tie."""
    wanted = _tokens(name)
    scored = sorted(
        (
            (len(wanted & tokens) / len(wanted | tokens), inst_id)
            for inst_id, candidate in candidates.items()
            if wanted and (tokens := _tokens(candidate))
        ),
        reverse=True,
    )
    if not scored or scored[0][0] < 0.8 or (len(scored) > 1 and scored[1][0] == scored[0][0]):
        return None
    return scored[0][1]


def _held_funds(session: Session, account_ids: list[int]) -> dict[int, set[int]]:
    """instrument id -> the folios that hold or ever traded it."""
    held: dict[int, set[int]] = defaultdict(set)
    snapshots = select(HoldingSnapshot.instrument_id, HoldingSnapshot.account_id).where(
        HoldingSnapshot.account_id.in_(account_ids)
    )
    trades = select(Txn.instrument_id, Txn.account_id).where(
        Txn.account_id.in_(account_ids), Txn.deleted_at.is_(None)
    )
    for query in (snapshots, trades):
        for instrument_id, account_id in session.execute(query):
            held[instrument_id].add(account_id)
    return held


def _fund_names(session: Session, held: dict[int, set[int]]) -> dict[int, str]:
    rows = session.execute(select(Instrument.id, Instrument.name).where(Instrument.id.in_(list(held))))
    return {inst_id: name for inst_id, name in rows}


def _folio_accounts(folios: list[Account], file_folio: str) -> list[Account]:
    base = file_folio.split("/")[0].strip().upper()
    return [a for a in folios if (a.identifier or "").split("/")[0].upper() == base]


def import_holdings(session: Session, owner: Person, f: GrowwFile) -> Report:
    as_of = common.statement_date(f)
    ref = f"file:groww-mf-holdings-{as_of}"
    folios = common.folios(session, owner)
    held = _held_funds(session, [a.id for a in folios])
    names = _fund_names(session, held)
    app = common.app_positions(session, as_of, [a.id for a in folios])
    tally = Tally()
    listed: defaultdict[int, set[int]] = defaultdict(set)
    for h in f.fund_holdings:
        accounts = _folio_accounts(folios, h.folio)
        if not accounts:
            tally.add(
                _holding_item(h, "unresolved", None, "Folio not in the app: add it from its CAMS statement")
            )
            continue
        folio_ids = {a.id for a in accounts}
        inst_id = best_match(h.name, {i: names[i] for i, accs in held.items() if accs & folio_ids})
        if inst_id is None:
            tally.add(_holding_item(h, "unresolved", None, "No fund of this name in the folio"))
            continue
        account = next((a for a in accounts if a.id in held[inst_id]), accounts[0])
        before = app.get((account.id, inst_id))
        record_holding(
            session,
            ref,
            account_id=account.id,
            instrument_id=inst_id,
            as_of=as_of,
            units=h.units,
            price=(h.value / h.units).quantize(Decimal("0.000001")) if h.units else None,
            value=h.value,
            cost=h.invested,
            record_price=False,  # the price is derived from the value, not quoted
        )
        listed[account.id].add(inst_id)
        if before is not None and common.same_units(before.units, h.units):
            tally.add(_holding_item(h, "matched", before, ""))
        elif before is None:
            tally.add(_holding_item(h, "added", None, "Not in the app"))
        else:
            tally.add(_holding_item(h, "updated", before, "Units differ; the statement is used"))
    # A folio the statement lists is complete: its other funds have been sold.
    for (account_id, inst_id), position in app.items():
        if account_id in listed and inst_id not in listed[account_id] and position.units:
            close_holding(session, ref, account_id=account_id, instrument_id=inst_id, as_of=as_of)
            tally.add(closed_item(names.get(inst_id, str(inst_id)), position))
    return tally.report(f)


def _holding_item(h: FundHolding, status: Status, before: networth.Position | None, note: str) -> Item:
    return Item(
        status=status,
        name=h.name,
        units_file=h.units,
        value_file=h.value,
        units_app=before.units if before else None,
        value_app=before.value if before else None,
        note=note,
    )


def import_orders(session: Session, owner: Person, f: GrowwFile) -> Report:
    folio_ids = [a.id for a in common.folios(session, owner)]
    held = _held_funds(session, folio_ids)
    names = _fund_names(session, held)
    txns: defaultdict[int, list[Txn]] = defaultdict(list)
    for t in session.scalars(select(Txn).where(Txn.account_id.in_(folio_ids), Txn.deleted_at.is_(None))):
        txns[t.instrument_id].append(t)
    last_snapshot = {
        (account_id, inst_id): day
        for account_id, inst_id, day in session.execute(
            select(HoldingSnapshot.account_id, HoldingSnapshot.instrument_id, func.max(HoldingSnapshot.as_of))
            .where(HoldingSnapshot.account_id.in_(folio_ids))
            .group_by(HoldingSnapshot.account_id, HoldingSnapshot.instrument_id)
        )
    }
    used: set[int] = set()
    tally = Tally()
    rows = []
    for o in f.fund_orders:
        inst_id = best_match(o.name, names)
        if inst_id is None:
            tally.add(_order_item(o, "unresolved", "Fund not in the app"))
            continue
        match = next(
            (
                t
                for t in txns[inst_id]
                if t.id not in used
                and t.units is not None
                and abs((t.trade_date - o.day).days) <= _ORDER_DATE_SLACK_DAYS
                and abs(abs(t.units) - o.units) <= _ORDER_UNITS_TOLERANCE
            ),
            None,
        )
        if match is not None:
            used.add(match.id)
            tally.add(_order_item(o, "matched", ""))
        elif len(held[inst_id]) != 1:
            tally.add(_order_item(o, "unresolved", "Held in several folios: cannot tell which"))
        else:
            (account_id,) = held[inst_id]
            if o.day <= last_snapshot.get((account_id, inst_id), date.min):
                tally.add(_order_item(o, "not_in_app", "Before the latest statement: already in its units"))
                continue
            rows.append(
                common.order_row(
                    account_id=account_id,
                    instrument_id=inst_id,
                    day=o.day,
                    side=o.side,
                    units=o.units,
                    price=o.nav,
                    value=o.amount,
                    name=o.name,
                    key=f"groww-mf|{inst_id}|{o.day}|{o.side}|{o.units}",
                )
            )
            tally.add(_order_item(o, "added", "Changes units (after the latest statement)"))
    insert_transactions(session, rows)
    return tally.report(f)


def _order_item(o: FundOrder, status: Status, note: str) -> Item:
    return Item(
        status=status,
        name=o.name,
        day=o.day,
        units_file=sign(o.side) * o.units,
        value_file=o.amount,
        note=note,
    )
