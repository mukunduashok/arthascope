"""The home overview: everyday accounts (bank, cards, wallets, cash) with balance and this month's flow."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics import spending
from app.analytics.networth import CASH_KINDS, positions
from app.db.enums import AccountKind
from app.db.models import Account, AppSetting, Institution, Person

EVERYDAY_KINDS = CASH_KINDS | {AccountKind.CREDIT_CARD}
SELECTION_KEY = "overview_account_ids"  # AppSetting: the accounts the user picked; absent = all of them


def saved_selection(session: Session) -> list[int] | None:
    """The accounts the user chose for the overview, or None while it still shows every everyday account."""
    setting = session.get(AppSetting, SELECTION_KEY)
    return None if setting is None else list(setting.value)


def save_selection(session: Session, account_ids: Collection[int] | None) -> None:
    """Remember the chosen accounts (None goes back to showing all of them). Caller commits."""
    setting = session.get(AppSetting, SELECTION_KEY)
    if account_ids is None:
        if setting is not None:
            session.delete(setting)
    elif setting is None:
        session.add(AppSetting(key=SELECTION_KEY, value=sorted(account_ids)))
    else:
        setting.value = sorted(account_ids)
    session.flush()


def everyday_account_ids(session: Session) -> set[int]:
    return set(
        session.scalars(
            select(Account.id).where(Account.closed_on.is_(None), Account.kind.in_(EVERYDAY_KINDS))
        )
    )


def count_everyday(session: Session, owner_id: int | None) -> int:
    query = select(func.count()).where(Account.closed_on.is_(None), Account.kind.in_(EVERYDAY_KINDS))
    if owner_id is not None:
        query = query.where(Account.owner_id == owner_id)
    return session.scalar(query) or 0


@dataclass(frozen=True, slots=True)
class AccountOverview:
    id: int
    name: str
    kind: AccountKind
    institution: str | None
    owner_id: int | None
    owner: str | None
    balance: Decimal | None  # None for credit cards (only their transactions are known) and unknown balances
    balance_as_of: date | None
    month_income: Decimal
    month_spending: Decimal


def account_overview(
    session: Session, today: date, *, owner_id: int | None = None, account_ids: Collection[int] | None = None
) -> list[AccountOverview]:
    """Open everyday accounts (of one person, or all; only `account_ids` when given) by kind then name,
    with the balance as of `today` and income / spending for `today`'s month."""
    query = (
        select(Account, Institution.name, Person.name)
        .outerjoin(Institution, Account.institution_id == Institution.id)
        .outerjoin(Person, Account.owner_id == Person.id)
        .where(Account.closed_on.is_(None), Account.kind.in_(EVERYDAY_KINDS))
        .order_by(Account.name)
    )
    if owner_id is not None:
        query = query.where(Account.owner_id == owner_id)
    if account_ids is not None:
        query = query.where(Account.id.in_(account_ids))
    rows = list(session.execute(query))
    cash_ids = [a.id for a, _, _ in rows if a.kind in CASH_KINDS]
    balances = {p.account_id: p for p in positions(session, today, account_ids=cash_ids)}
    flows = spending.account_month_totals(session, spending.month_start(today), owner_id)
    zero = (Decimal(0), Decimal(0))
    return [
        AccountOverview(
            id=a.id,
            name=a.display_name,
            kind=a.kind,
            institution=institution,
            owner_id=a.owner_id,
            owner=owner,
            balance=balances[a.id].value if a.id in balances else None,
            balance_as_of=balances[a.id].value_date if a.id in balances else None,
            month_income=flows.get(a.id, zero)[0],
            month_spending=flows.get(a.id, zero)[1],
        )
        for a, institution, owner in rows
    ]
