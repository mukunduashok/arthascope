"""Find-or-create the shared entities parsers need. Existing rows are only filled in, never overwritten."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.crypto import Cipher
from app.db.enums import AccountKind, InstitutionKind, Relation
from app.db.models import Account, Institution, Instrument, Person

_GLOBALLY_UNIQUE = {AccountKind.DEMAT, AccountKind.NPS}


def person_for_pan(session: Session, cipher: Cipher, pan: str | None, name: str | None) -> Person | None:
    """Match by PAN fingerprint; unknown PAN creates a person (the first one becomes 'self')."""
    if not pan or not pan.strip():
        return None
    fingerprint = cipher.fingerprint(pan)
    person = session.scalar(select(Person).where(Person.pan_hmac == fingerprint))
    if person is None:
        is_first = session.scalar(select(Person.id).limit(1)) is None
        person = Person(
            name=(name or "Unknown").strip().title(),
            relation=Relation.SELF if is_first else Relation.OTHER,
            is_primary=is_first,
            pan_hmac=fingerprint,
            pan_last4=pan.strip().upper()[-4:],
        )
        session.add(person)
        session.flush()
    return person


def institution(session: Session, name: str, kind: InstitutionKind) -> Institution:
    name = " ".join(name.split())
    inst = session.scalar(select(Institution).where(Institution.name == name))
    if inst is None:
        inst = Institution(name=name, kind=kind)
        session.add(inst)
        session.flush()
    return inst


def account(
    session: Session,
    *,
    kind: AccountKind,
    identifier: str,
    name: str,
    owner_id: int | None,
    institution_id: int | None,
) -> Account:
    """Match by kind + identifier. A row created without an institution (e.g. a folio first seen in a
    CDSL CAS) is the same account as one with it (seen later in a CAMS CAS). A demat (DP + client id) or
    PRAN is unique on its own, whatever the statement calls the depository participant or fund."""
    query = select(Account).where(Account.kind == kind, Account.identifier == identifier)
    if institution_id is not None and kind not in _GLOBALLY_UNIQUE:
        query = query.where(or_(Account.institution_id == institution_id, Account.institution_id.is_(None)))
    acct = session.scalars(query.order_by(Account.institution_id.is_(None), Account.id)).first()
    if acct is None:
        acct = Account(kind=kind, identifier=identifier, name=name, details={})
        session.add(acct)
    if acct.owner_id is None:
        acct.owner_id = owner_id
    if acct.institution_id is None:
        acct.institution_id = institution_id
    session.flush()
    return acct


def instrument(
    session: Session,
    *,
    isin: str | None,
    amfi_code: str | None,
    loaded: Mapping[str, Instrument] | None = None,
    **fields: Any,
) -> Instrument | None:
    """Match by ISIN, then AMFI code. `fields` set a new row and fill empty columns of an existing one.
    `loaded` holds instruments the caller fetched by ISIN in one query (a file with many lines): the ISIN
    lookup then costs nothing."""
    if not isin and not amfi_code:
        return None
    inst = None
    if isin:
        inst = (
            loaded.get(isin)
            if loaded is not None
            else session.scalar(select(Instrument).where(Instrument.isin == isin))
        )
    if inst is None and amfi_code:
        inst = session.scalar(select(Instrument).where(Instrument.amfi_code == amfi_code))
    if inst is None:
        inst = Instrument(isin=isin, amfi_code=amfi_code, terms={}, **fields)
        session.add(inst)
    else:
        if inst.isin is None and isin:
            inst.isin = isin
        if inst.amfi_code is None and amfi_code and not _amfi_taken(session, amfi_code):
            inst.amfi_code = amfi_code
        for key, value in fields.items():
            if getattr(inst, key) is None and value is not None:
                setattr(inst, key, value)
        # Some sources only know the ISIN; a later source with a real name replaces that placeholder.
        name = fields.get("name")
        if name and inst.name == inst.isin and name != inst.isin:
            inst.name = name
    session.flush()
    return inst


def _amfi_taken(session: Session, amfi_code: str) -> bool:
    return session.scalar(select(Instrument.id).where(Instrument.amfi_code == amfi_code)) is not None
