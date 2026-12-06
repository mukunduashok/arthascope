from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.cards import STATEMENT_DAY_KEY
from app.api.deps import SessionDep, get_or_404
from app.db.enums import AccountKind, Relation
from app.db.models import Account, Institution, Person
from app.domain import accounts

router = APIRouter(prefix="/api", tags=["accounts"])


class DebitCardOut(BaseModel):
    suffix: str  # last digits
    nickname: str | None


class LedgerAccountOut(BaseModel):
    id: int
    name: str
    nickname: str | None
    kind: AccountKind
    institution: str | None
    owner_id: int | None
    owner: str | None
    is_card_only: bool  # a placeholder for a debit card whose savings account isn't known yet
    debit_cards: list[DebitCardOut]  # cards linked to this bank account
    statement_day: int | None  # credit cards: day of the month the statement is generated


def _nickname(value: str | None) -> str | None:
    return (value or "").strip() or None


class AccountUpdate(BaseModel):
    """Only the fields sent change; null clears one."""

    owner_id: int | None = None
    nickname: str | None = Field(default=None, max_length=60)
    statement_day: int | None = Field(default=None, ge=1, le=31)

    _strip_nickname = field_validator("nickname")(_nickname)


class DebitCardUpdate(BaseModel):
    nickname: str | None = Field(max_length=60)

    _strip_nickname = field_validator("nickname")(_nickname)


class PersonOut(BaseModel):
    id: int
    name: str
    relation: Relation
    is_primary: bool


class PersonUpdate(BaseModel):
    relation: Relation | None = None
    is_primary: bool | None = None


def _accounts_out(session: Session, account_id: int | None = None) -> list[LedgerAccountOut]:
    query = (
        select(Account, Institution.name, Person.name)
        .outerjoin(Institution, Account.institution_id == Institution.id)
        .outerjoin(Person, Account.owner_id == Person.id)
        .where(Account.closed_on.is_(None))
        .order_by(Account.name)
    )
    if account_id is not None:
        query = query.where(Account.id == account_id)
    return [
        LedgerAccountOut(
            id=a.id,
            name=a.name,
            nickname=a.nickname,
            kind=a.kind,
            institution=inst,
            owner_id=a.owner_id,
            owner=owner,
            is_card_only=bool(a.identifier and a.identifier.startswith("card-")),
            debit_cards=[
                DebitCardOut(suffix=suffix, nickname=a.details.get("debit_card_nicknames", {}).get(suffix))
                for suffix in a.details.get("debit_cards", [])
            ],
            statement_day=a.details.get(STATEMENT_DAY_KEY),
        )
        for a, inst, owner in session.execute(query)
    ]


@router.get("/accounts")
def list_accounts(session: SessionDep) -> list[LedgerAccountOut]:
    """Open accounts, by name."""
    return _accounts_out(session)


@router.patch("/accounts/{account_id}")
def update_account(account_id: int, body: AccountUpdate, session: SessionDep) -> LedgerAccountOut:
    """Change whose account it is, its nickname, or (credit cards) its statement day. Null clears a field."""
    account = get_or_404(session, Account, account_id, "account")
    sent = body.model_fields_set
    if "owner_id" in sent:
        if body.owner_id is not None and session.get(Person, body.owner_id) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown person")
        account.owner_id = body.owner_id
    if "nickname" in sent:
        account.nickname = body.nickname
    if "statement_day" in sent:
        if body.statement_day is not None and account.kind != AccountKind.CREDIT_CARD:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Only credit cards have a statement day"
            )
        details = {k: v for k, v in account.details.items() if k != STATEMENT_DAY_KEY}
        if body.statement_day is not None:
            details[STATEMENT_DAY_KEY] = body.statement_day
        account.details = details
    session.commit()
    return _accounts_out(session, account_id)[0]


@router.put("/accounts/{account_id}/debit-cards/{suffix}")
def set_debit_card_nickname(
    account_id: int, suffix: str, body: DebitCardUpdate, session: SessionDep
) -> LedgerAccountOut:
    """Nickname for one of a bank account's debit cards (null clears it)."""
    account = get_or_404(session, Account, account_id, "account")
    if suffix not in account.details.get("debit_cards", []):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown debit card")
    nicknames = {k: v for k, v in account.details.get("debit_card_nicknames", {}).items() if k != suffix}
    if body.nickname:
        nicknames[suffix] = body.nickname
    account.details = {**account.details, "debit_card_nicknames": nicknames}
    session.commit()
    return _accounts_out(session, account_id)[0]


@router.post("/accounts/{account_id}/merge-into/{target_id}")
def merge_account(account_id: int, target_id: int, session: SessionDep) -> LedgerAccountOut:
    """The same real account was created twice: move this one's transactions, balances and holdings onto
    `target_id` and delete it. A debit-card account (••card-1234) teaches the target its card."""
    try:
        accounts.merge(session, account_id, target_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    session.commit()
    return _accounts_out(session, target_id)[0]


@router.get("/people")
def list_people(session: SessionDep) -> list[PersonOut]:
    """Household members (created from CAS statements); you first."""
    rows = session.scalars(select(Person).order_by(Person.is_primary.desc(), Person.name))
    return [PersonOut(id=p.id, name=p.name, relation=p.relation, is_primary=p.is_primary) for p in rows]


@router.patch("/people/{person_id}")
def update_person(person_id: int, body: PersonUpdate, session: SessionDep) -> PersonOut:
    """Change a relation, or mark who you are (`is_primary`: the others stop being primary)."""
    person = get_or_404(session, Person, person_id, "person")
    if body.is_primary:
        accounts.set_primary(session, person)
    elif body.is_primary is False:
        person.is_primary = False
    if body.relation is not None:
        person.relation = body.relation
    session.commit()
    return PersonOut(id=person.id, name=person.name, relation=person.relation, is_primary=person.is_primary)
