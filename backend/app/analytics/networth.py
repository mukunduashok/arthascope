"""Net worth: value of every holding and cash account on a date, from statements, transactions and prices.

Rules (docs/design/06-prices-and-networth.md):
- Holding units = latest statement snapshot on/before the date, adjusted by transactions after it.
  No snapshot: units from transactions alone (e.g. a bond bought after the last statement).
- Value = units x latest price on/before the date. Without a market price: the snapshot value minus
  principal repaid since (bonds at book value), or units x the last transaction price.
- A maturity transaction after the snapshot closes the holding, and so does a maturity date before the day
  (a statement can still list a bond for a while after it was redeemed).
- A holding that no statement lists is only what was bought after the account's latest statement.
- Cash accounts: latest balance snapshot on/before the date.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import ColumnElement, delete, func, select, true
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.core.time import IST
from app.db import locks
from app.db.enums import AccountKind, AssetClass, InstrumentKind, InvestmentTxnKind
from app.db.locks import xact_lock
from app.db.models import (
    Account,
    BalanceSnapshot,
    HoldingSnapshot,
    Instrument,
    InvestmentTransaction,
    Person,
    Price,
    Valuation,
)

CASH_KINDS = {AccountKind.SAVINGS, AccountKind.CURRENT, AccountKind.WALLET, AccountKind.CASH}


class HoldingType(StrEnum):
    """What a holding is, in everyday terms (asset class says what it is exposed to: an NPS equity scheme is
    equity, but it is still "NPS")."""

    MUTUAL_FUNDS = "mutual_funds"
    STOCKS = "stocks"
    ETFS = "etfs"
    BONDS = "bonds"
    GOLD = "gold"
    REITS_INVITS = "reits_invits"
    NPS = "nps"
    DEPOSITS = "deposits"
    PROVIDENT_FUNDS = "provident_funds"
    INSURANCE = "insurance"
    PROPERTY = "property"
    CRYPTO = "crypto"
    BANK_ACCOUNTS = "bank_accounts"
    PREPAID_CARDS_WALLETS = "prepaid_cards_wallets"
    CASH = "cash"
    OTHER = "other"


_TYPE_BY_INSTRUMENT = {
    InstrumentKind.MUTUAL_FUND: HoldingType.MUTUAL_FUNDS,
    InstrumentKind.STOCK: HoldingType.STOCKS,
    InstrumentKind.ETF: HoldingType.ETFS,
    InstrumentKind.BOND: HoldingType.BONDS,
    InstrumentKind.GOVERNMENT_SECURITY: HoldingType.BONDS,
    InstrumentKind.SGB: HoldingType.GOLD,
    InstrumentKind.GOLD: HoldingType.GOLD,
    InstrumentKind.REIT: HoldingType.REITS_INVITS,
    InstrumentKind.INVIT: HoldingType.REITS_INVITS,
    InstrumentKind.NPS_SCHEME: HoldingType.NPS,
    InstrumentKind.FIXED_DEPOSIT: HoldingType.DEPOSITS,
    InstrumentKind.RECURRING_DEPOSIT: HoldingType.DEPOSITS,
    InstrumentKind.PPF: HoldingType.PROVIDENT_FUNDS,
    InstrumentKind.EPF: HoldingType.PROVIDENT_FUNDS,
    InstrumentKind.INSURANCE: HoldingType.INSURANCE,
    InstrumentKind.PROPERTY: HoldingType.PROPERTY,
    InstrumentKind.CRYPTO: HoldingType.CRYPTO,
}
_TYPE_BY_ACCOUNT = {
    AccountKind.SAVINGS: HoldingType.BANK_ACCOUNTS,
    AccountKind.CURRENT: HoldingType.BANK_ACCOUNTS,
    AccountKind.WALLET: HoldingType.PREPAID_CARDS_WALLETS,
    AccountKind.CASH: HoldingType.CASH,
    AccountKind.NPS: HoldingType.NPS,
    AccountKind.EPF: HoldingType.PROVIDENT_FUNDS,
    AccountKind.PPF: HoldingType.PROVIDENT_FUNDS,
    AccountKind.FIXED_DEPOSIT: HoldingType.DEPOSITS,
    AccountKind.RECURRING_DEPOSIT: HoldingType.DEPOSITS,
    AccountKind.GOLD: HoldingType.GOLD,
    AccountKind.PROPERTY: HoldingType.PROPERTY,
    AccountKind.INSURANCE: HoldingType.INSURANCE,
}


def holding_type(
    account_kind: AccountKind | str, instrument_kind: InstrumentKind | str | None
) -> HoldingType:
    if instrument_kind is not None and (t := _TYPE_BY_INSTRUMENT.get(InstrumentKind(instrument_kind))):
        return t
    return _TYPE_BY_ACCOUNT.get(AccountKind(account_kind), HoldingType.OTHER)


_ZERO = Decimal(0)
_PAISA = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class Position:
    account_id: int
    instrument_id: int | None  # None for cash accounts
    asset_class: AssetClass
    units: Decimal | None
    price: Decimal | None
    value_date: date | None  # date of the price / statement / balance the value is based on
    value: Decimal


@dataclass(slots=True)
class _Series[T]:
    """Items in ascending key order (a date), looked up "as of" a key."""

    keys: list[Any] = field(default_factory=list)
    items: list[T] = field(default_factory=list)

    def add(self, key: Any, item: T) -> None:
        self.keys.append(key)
        self.items.append(item)

    def upto(self, key: Any) -> list[T]:
        return self.items[: bisect_right(self.keys, key)]

    def latest(self, key: Any) -> T | None:
        n = bisect_right(self.keys, key)
        return self.items[n - 1] if n else None


def _series[T]() -> defaultdict[Any, _Series[T]]:
    return defaultdict(_Series)


@dataclass(slots=True)
class _Inputs:
    """Everything valuations need, loaded once so any number of dates can be valued in memory."""

    snapshots: defaultdict[tuple[int, int], _Series[HoldingSnapshot]] = field(default_factory=_series)
    txns: defaultdict[tuple[int, int], _Series[InvestmentTransaction]] = field(default_factory=_series)
    statements: defaultdict[int, _Series[date]] = field(default_factory=_series)
    prices: defaultdict[int, _Series[tuple[Decimal, date]]] = field(default_factory=_series)
    balances: defaultdict[int, _Series[tuple[Decimal, datetime]]] = field(default_factory=_series)
    asset_class: dict[int, AssetClass] = field(default_factory=dict)
    maturity: dict[int, date | None] = field(default_factory=dict)


def positions(session: Session, as_of: date, *, account_ids: Collection[int] | None = None) -> list[Position]:
    return positions_for(session, [as_of], account_ids=account_ids)[as_of]


def positions_for(
    session: Session, days: Iterable[date], *, account_ids: Collection[int] | None = None
) -> dict[date, list[Position]]:
    """Positions on each day (of all accounts, or only `account_ids`), from one load of the data."""
    data = _load(session, account_ids)
    return {day: _holdings(data, day) + _cash(data, day) for day in days}


def _load(s: Session, account_ids: Collection[int] | None) -> _Inputs:
    def in_scope(column: InstrumentedAttribute[int]) -> ColumnElement[bool]:
        return true() if account_ids is None else column.in_(account_ids)

    data = _Inputs()
    for snap in s.scalars(
        select(HoldingSnapshot)
        .where(in_scope(HoldingSnapshot.account_id))
        .order_by(HoldingSnapshot.as_of, HoldingSnapshot.id)
    ):
        data.snapshots[(snap.account_id, snap.instrument_id)].add(snap.as_of, snap)
        data.statements[snap.account_id].add(snap.as_of, snap.as_of)
    for t in s.scalars(
        select(InvestmentTransaction)
        .where(InvestmentTransaction.deleted_at.is_(None), in_scope(InvestmentTransaction.account_id))
        .order_by(InvestmentTransaction.trade_date, InvestmentTransaction.id)
    ):
        data.txns[(t.account_id, t.instrument_id)].add(t.trade_date, t)
    held = {instrument_id for _, instrument_id in data.snapshots.keys() | data.txns.keys()}
    for i, c, m in s.execute(select(Instrument.id, Instrument.asset_class, Instrument.maturity_date)):
        data.asset_class[i], data.maturity[i] = c, m
    for p in s.scalars(select(Price).where(Price.instrument_id.in_(held)).order_by(Price.price_date)):
        data.prices[p.instrument_id].add(p.price_date, (p.price, p.price_date))
    cash_balances = (
        select(BalanceSnapshot.account_id, BalanceSnapshot.balance, BalanceSnapshot.as_of)
        .join(Account, BalanceSnapshot.account_id == Account.id)
        .where(
            Account.kind.in_(CASH_KINDS), Account.closed_on.is_(None), in_scope(BalanceSnapshot.account_id)
        )
        .order_by(BalanceSnapshot.as_of)
    )
    for account_id, balance, at in s.execute(cash_balances):
        data.balances[account_id].add(at, (balance, at))
    return data


def _holdings(data: _Inputs, as_of: date) -> list[Position]:
    out = []
    for key in data.snapshots.keys() | data.txns.keys():
        account_id, instrument_id = key
        snap = data.snapshots[key].latest(as_of) if key in data.snapshots else None
        key_txns = data.txns[key].upto(as_of) if key in data.txns else []
        if snap is None and not key_txns:
            continue
        if (matures := data.maturity[instrument_id]) is not None and matures < as_of:
            continue
        if snap is None:
            # Never in a statement: only trades after the account's latest statement can be holdings
            # (the statement would have listed anything bought before it).
            last_statement = (
                data.statements[account_id].latest(as_of) if account_id in data.statements else None
            )
            key_txns = [t for t in key_txns if t.trade_date > (last_statement or date.min)]
        price = data.prices[instrument_id].latest(as_of) if instrument_id in data.prices else None
        valued = value_holding(snap, key_txns, price)
        if valued is not None:
            units, price_, value_date, value = valued
            out.append(
                Position(
                    account_id,
                    instrument_id,
                    data.asset_class[instrument_id],
                    units,
                    price_,
                    value_date,
                    value,
                )
            )
    return out


def value_holding(
    snap: HoldingSnapshot | None,
    txns: list[InvestmentTransaction],
    price: tuple[Decimal, date] | None,
) -> tuple[Decimal, Decimal | None, date | None, Decimal] | None:
    """(units, price, value date, value) of one holding, or None if it is closed / unknown."""
    since = snap.as_of if snap else date.min
    later = [t for t in txns if t.trade_date > since]
    if any(t.kind == InvestmentTxnKind.MATURITY for t in later):
        return None
    if snap is None and not any(t.units for t in txns):
        return None  # e.g. only coupon credits seen
    units = (snap.units if snap and snap.units is not None else _ZERO) + sum(
        (t.units for t in later if t.units is not None), _ZERO
    )
    if units <= 0:
        return None
    if price is not None:
        return units, price[0], price[1], (units * price[0]).quantize(_PAISA)
    if snap is not None and not any(t.units for t in later):
        repaid = sum((t.amount for t in later if t.kind == InvestmentTxnKind.PRINCIPAL_REPAYMENT), _ZERO)
        return units, snap.price, snap.as_of, max(snap.value - repaid, _ZERO)
    last = next((t for t in reversed(txns) if t.price and t.units), None)
    if last is not None and last.price is not None:
        return units, last.price, last.trade_date, (units * last.price).quantize(_PAISA)
    return None


def _cash(data: _Inputs, as_of: date) -> list[Position]:
    end_of_day = datetime.combine(as_of, time.max, tzinfo=IST)
    out = []
    for account_id, series in data.balances.items():
        if (latest := series.latest(end_of_day)) is not None:
            balance, at = latest
            out.append(
                Position(account_id, None, AssetClass.CASH, None, None, at.astimezone(IST).date(), balance)
            )
    return sorted(out, key=lambda p: p.account_id)


@dataclass(frozen=True, slots=True)
class Holding:
    """A position with the names and kinds a report needs."""

    account_id: int
    account: str
    account_kind: AccountKind
    owner_id: int | None
    owner: str | None
    instrument_id: int | None
    instrument: str | None
    type: HoldingType
    asset_class: AssetClass
    units: Decimal | None
    price: Decimal | None
    value_date: date | None
    maturity_date: date | None
    value: Decimal


@dataclass(frozen=True, slots=True)
class OwnerTotal:
    owner_id: int | None  # None: accounts nobody owns yet
    owner: str | None
    value: Decimal


@dataclass(frozen=True, slots=True)
class NetWorth:
    as_of: date
    total: Decimal
    by_asset_class: dict[AssetClass, Decimal]
    by_type: dict[HoldingType, Decimal]
    by_account_kind: dict[AccountKind, Decimal]
    by_owner: list[OwnerTotal]  # largest first
    holdings: list[Holding]  # largest first


def net_worth(session: Session, as_of: date, *, owner_id: int | None = None) -> NetWorth:
    """Everything held on a date, with totals by asset class, type, account kind and owner (of one
    person's accounts when `owner_id` is given)."""
    accounts = {a.id: a for a in session.scalars(select(Account))}
    scope = None if owner_id is None else [a.id for a in accounts.values() if a.owner_id == owner_id]
    pos = sorted(positions(session, as_of, account_ids=scope), key=lambda p: -p.value)
    people = {p.id: p.name for p in session.scalars(select(Person))}
    instruments = {i.id: i for i in session.scalars(select(Instrument))}

    by_class: defaultdict[AssetClass, Decimal] = defaultdict(Decimal)
    by_type: defaultdict[HoldingType, Decimal] = defaultdict(Decimal)
    by_kind: defaultdict[AccountKind, Decimal] = defaultdict(Decimal)
    by_owner: defaultdict[int | None, Decimal] = defaultdict(Decimal)
    holdings = []
    for p in pos:
        account = accounts[p.account_id]
        instrument = instruments[p.instrument_id] if p.instrument_id else None
        kind = holding_type(account.kind, instrument.kind if instrument else None)
        by_class[p.asset_class] += p.value
        by_type[kind] += p.value
        by_kind[account.kind] += p.value
        by_owner[account.owner_id] += p.value
        holdings.append(
            Holding(
                account_id=account.id,
                account=account.display_name,
                account_kind=account.kind,
                owner_id=account.owner_id,
                owner=people.get(account.owner_id) if account.owner_id else None,
                instrument_id=p.instrument_id,
                instrument=instrument.name if instrument else None,
                type=kind,
                asset_class=p.asset_class,
                units=p.units,
                price=p.price,
                value_date=p.value_date,
                maturity_date=instrument.maturity_date if instrument else None,
                value=p.value,
            )
        )
    owners = sorted(
        (OwnerTotal(oid, people.get(oid) if oid else None, v) for oid, v in by_owner.items()),
        key=lambda o: -o.value,
    )
    return NetWorth(
        as_of=as_of,
        total=sum((p.value for p in pos), Decimal(0)),
        by_asset_class=dict(by_class),
        by_type=dict(by_type),
        by_account_kind=dict(by_kind),
        by_owner=owners,
        holdings=holdings,
    )


def save_valuation(session: Session, as_of: date, *, rows: list[Position] | None = None) -> int:
    """Store the day's positions (`rows`, or computed now), replacing an earlier run for the same day.
    Does not commit. Concurrent writers take turns (advisory lock)."""
    if rows is None:
        rows = positions(session, as_of)
    _store_valuations(session, {as_of: rows})
    return len(rows)


_INSERT_CHUNK = 2000  # rows per INSERT, well under PostgreSQL's limit of bind parameters


def _store_valuations(session: Session, by_day: dict[date, list[Position]]) -> None:
    """Replace the stored days with `by_day`: one DELETE and a few multi-row INSERTs, however many days."""
    xact_lock(session, locks.VALUATIONS)
    session.execute(delete(Valuation).where(Valuation.as_of.in_(by_day)))
    rows = [
        {
            "as_of": day,
            "account_id": p.account_id,
            "instrument_id": p.instrument_id,
            "units": p.units,
            "price": p.price,
            "value": p.value,
        }
        for day, positions_ in by_day.items()
        for p in positions_
    ]
    for start in range(0, len(rows), _INSERT_CHUNK):
        session.execute(insert(Valuation).values(rows[start : start + _INSERT_CHUNK]))


def first_data_day(session: Session) -> date | None:
    """Earliest statement or balance. (Fund transactions can go back to inception, but before the first
    statement nothing else is known, so totals from then on would only show data coverage growing.)"""
    days = [session.scalar(select(func.min(HoldingSnapshot.as_of)))]
    first_balance = session.scalar(select(func.min(BalanceSnapshot.as_of)))
    if first_balance is not None:
        days.append(first_balance.astimezone(IST).date())
    known = [d for d in days if d is not None]
    return min(known) if known else None


class ValuationBusy(Exception):
    """Another process is already writing valuations."""


def rebuild_busy(session: Session) -> bool:
    """Is a rebuild running right now? Ends the session's transaction."""
    free = xact_lock(session, locks.VALUATIONS, wait=False)
    session.rollback()
    return not free


def rebuild_history(session: Session, until: date, *, only_missing: bool = True) -> int:
    """Valuations every Monday from the first known data up to `until` (the past as the data shows it: latest
    statement/balance and price known on each day). `only_missing` keeps days already stored; otherwise
    stored days are recomputed too. Does not commit; the lock is held until the caller does.
    Returns how many days were written; raises ValuationBusy if another rebuild or valuation is running."""
    if not xact_lock(session, locks.VALUATIONS, wait=False):
        raise ValuationBusy
    start = first_data_day(session)
    if start is None:
        return 0
    stored = set(session.scalars(select(Valuation.as_of).distinct().where(Valuation.as_of <= until)))
    first_monday = start + timedelta(days=-start.weekday() % 7)
    weekly = {first_monday + timedelta(days=n) for n in range(0, (until - first_monday).days + 1, 7)}
    weekly.add(until)
    # A full rebuild also recomputes the days the worker stored (e.g. after merging accounts).
    days = sorted(weekly - stored if only_missing else weekly | stored)
    if not days:
        return 0
    _store_valuations(session, positions_for(session, days))
    return len(days)
