"""Helpers shared by the Groww stock and fund imports: who owns what, what the app held, order rows."""

from collections.abc import Collection
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics import networth
from app.db.base import Source
from app.db.enums import AccountKind, InvestmentTxnKind
from app.db.models import Account, Institution, Person
from app.domain.groww.files import GrowwFile, Side, sign

_UNITS_TOLERANCE = Decimal("0.001")


class BrokerImportError(ValueError):
    """The file cannot be imported (unsupported, or its owner has no matching account)."""


def person(session: Session, holder: str) -> Person:
    people = session.scalars(select(Person).where(func.lower(func.trim(Person.name)) == holder.lower())).all()
    if len(people) != 1:
        raise BrokerImportError("The account holder in the file matches no household member")
    return people[0]


def groww_demat(session: Session, owner: Person) -> Account:
    accounts = session.scalars(
        select(Account)
        .join(Institution, Account.institution_id == Institution.id)
        .where(
            Account.kind == AccountKind.DEMAT,
            Account.owner_id == owner.id,
            Institution.name.ilike("%groww%"),
        )
    ).all()
    if len(accounts) != 1:
        raise BrokerImportError("Expected exactly one Groww demat account for this person")
    return accounts[0]


def folios(session: Session, owner: Person) -> list[Account]:
    return list(
        session.scalars(
            select(Account)
            .where(Account.kind == AccountKind.MF_FOLIO, Account.owner_id == owner.id)
            .order_by(Account.id)
        )
    )


def statement_date(f: GrowwFile) -> date:
    if f.as_of is None:
        raise BrokerImportError("The statement has no 'as on' date")
    return f.as_of


def app_positions(
    session: Session, day: date, account_ids: Collection[int]
) -> dict[tuple[int, int], networth.Position]:
    """What the app held on `day` in these accounts: (account id, instrument id) -> position."""
    return {
        (p.account_id, p.instrument_id): p
        for p in networth.positions(session, day, account_ids=account_ids)
        if p.instrument_id is not None
    }


def same_units(a: Decimal | None, b: Decimal) -> bool:
    return a is not None and abs(a - b) <= _UNITS_TOLERANCE


def order_row(
    *,
    account_id: int,
    instrument_id: int,
    day: date,
    side: Side,
    units: Decimal,
    price: Decimal,
    value: Decimal,
    name: str,
    key: str,
) -> dict[str, object]:
    return {
        "account_id": account_id,
        "instrument_id": instrument_id,
        "trade_date": day,
        "kind": InvestmentTxnKind.BUY if side == "BUY" else InvestmentTxnKind.SELL,
        "units": sign(side) * units,
        "price": price.quantize(Decimal("0.000001")),
        "amount": -sign(side) * value,  # cash flow to you: a purchase is negative
        "charges": Decimal(0),
        "description": name[:500],
        "details": {},
        "dedupe_key": key[:128],
        "source": Source.FILE,
        "source_ref": "file:groww-orders",
        "locked": False,
    }
