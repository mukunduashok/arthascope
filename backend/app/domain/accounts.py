"""Account housekeeping: merging duplicates and giving accounts an owner.

- Merge: one real account that was created twice (e.g. a demat whose depository participant was renamed
  between statements, or a debit card first seen before its savings account was known).
- Owners: CAS folios get one from the PAN; bank accounts get the owner of the Gmail mailbox their alerts
  arrive in (when only one mailbox has seen them).
"""

from collections.abc import Collection
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.db.enums import Relation
from app.db.models import Account, GmailAccount, Person

# Rows that would collide on the target's unique keys are duplicates of rows it already has.
MERGE_SQL = (
    """DELETE FROM holding_snapshot s USING holding_snapshot t
       WHERE s.account_id = :src AND t.account_id = :dst
         AND s.instrument_id = t.instrument_id AND s.as_of = t.as_of""",
    "UPDATE holding_snapshot SET account_id = :dst WHERE account_id = :src",
    """DELETE FROM investment_transaction s USING investment_transaction t
       WHERE s.account_id = :src AND t.account_id = :dst AND s.dedupe_key = t.dedupe_key""",
    "UPDATE investment_transaction SET account_id = :dst WHERE account_id = :src",
    """DELETE FROM cash_transaction s USING cash_transaction t
       WHERE s.account_id = :src AND t.account_id = :dst AND s.dedupe_key = t.dedupe_key""",
    "UPDATE cash_transaction SET account_id = :dst WHERE account_id = :src",
    "UPDATE cash_transaction SET counter_account_id = :dst WHERE counter_account_id = :src",
    # A transfer between the two halves of the same account is no transfer at all.
    """UPDATE cash_transaction SET counter_account_id = NULL, category_id = NULL, category_source = NULL
       WHERE account_id = :dst AND counter_account_id = :dst""",
    """DELETE FROM balance_snapshot s USING balance_snapshot t
       WHERE s.account_id = :src AND t.account_id = :dst AND s.as_of = t.as_of AND s.source = t.source""",
    "UPDATE balance_snapshot SET account_id = :dst WHERE account_id = :src",
    """DELETE FROM goal_link s USING goal_link t
       WHERE s.account_id = :src AND t.account_id = :dst AND s.goal_id = t.goal_id
         AND s.instrument_id IS NOT DISTINCT FROM t.instrument_id""",
    "UPDATE goal_link SET account_id = :dst WHERE account_id = :src",
    "UPDATE recurring_item SET account_id = :dst WHERE account_id = :src",
    "DELETE FROM valuation WHERE account_id = :src",  # rebuilt from the merged data
    """UPDATE account d SET owner_id = coalesce(d.owner_id, s.owner_id),
                            institution_id = coalesce(d.institution_id, s.institution_id),
                            opened_on = least(d.opened_on, s.opened_on)
       FROM account s WHERE d.id = :dst AND s.id = :src""",
    "DELETE FROM account WHERE id = :src",
)


def _merge_sql(session: Session, source_id: int, target_id: int) -> None:
    for statement in MERGE_SQL:
        session.execute(text(statement), {"src": source_id, "dst": target_id})


def merge(session: Session, source_id: int, target_id: int) -> Account:
    """Move everything of `source` onto `target` and delete `source`. Caller commits."""
    if source_id == target_id:
        raise ValueError("Pick two different accounts")
    source, target = session.get(Account, source_id), session.get(Account, target_id)
    if source is None or target is None:
        raise LookupError("Unknown account")
    if source.kind != target.kind:
        raise ValueError(f"Can't merge a {source.kind} account into a {target.kind} account")
    # A phantom card account ("card-1234") tells us which card belongs to the target.
    cards = list(target.details.get("debit_cards", []))
    card_nicknames: dict[str, str] = {
        **source.details.get("debit_card_nicknames", {}),
        **target.details.get("debit_card_nicknames", {}),
    }
    nickname = target.nickname
    if source.identifier and source.identifier.startswith("card-"):
        suffix = source.identifier.removeprefix("card-")
        cards.append(suffix)
        if source.nickname:
            card_nicknames.setdefault(suffix, source.nickname)
    else:
        nickname = nickname or source.nickname
    cards += source.details.get("debit_cards", [])
    details: dict[str, Any] = {**source.details, **target.details}
    if cards:
        details["debit_cards"] = sorted(set(cards))
    if card_nicknames:
        details["debit_card_nicknames"] = card_nicknames
    session.flush()
    _merge_sql(session, source_id, target_id)
    session.expire_all()
    target = session.get_one(Account, target_id)
    target.details = details
    target.nickname = nickname
    session.flush()
    return target


def mailbox_owner(session: Session, mailbox_id: int | None) -> int | None:
    """The person who owns the Gmail mailbox an email came from."""
    if mailbox_id is None:
        return None
    return session.scalar(select(GmailAccount.owner_id).where(GmailAccount.id == mailbox_id))


def mailboxes_of(session: Session, account_ids: Collection[int]) -> dict[int, set[int]]:
    """Gmail accounts whose emails produced each account's transactions or balances (one query)."""
    if not account_ids:
        return {}
    rows = session.execute(
        text(
            """SELECT DISTINCT account_id, split_part(source_ref, ':', 1) FROM (
                 SELECT account_id, source_ref FROM cash_transaction
                   WHERE account_id = ANY(:ids) AND source = 'gmail'
                 UNION ALL
                 SELECT account_id, source_ref FROM balance_snapshot
                   WHERE account_id = ANY(:ids) AND source = 'gmail'
               ) r WHERE source_ref IS NOT NULL"""
        ),
        {"ids": list(account_ids)},
    )
    out: dict[int, set[int]] = {}
    for account_id, mailbox in rows:
        if mailbox.isdigit():
            out.setdefault(account_id, set()).add(int(mailbox))
    return out


def assign_owners_from_mailboxes(session: Session) -> int:
    """Accounts without an owner whose emails all come from one mailbox with an owner get that owner.
    Returns how many accounts changed. Caller commits."""
    mailbox_owner = {
        g.id: g.owner_id
        for g in session.scalars(select(GmailAccount).where(GmailAccount.owner_id.isnot(None)))
    }
    if not mailbox_owner:
        return 0
    ownerless = list(session.scalars(select(Account).where(Account.owner_id.is_(None))))
    boxes = mailboxes_of(session, [a.id for a in ownerless])
    changed = 0
    for account in ownerless:
        mine = boxes.get(account.id, set())
        if len(mine) == 1 and (owner := mailbox_owner.get(next(iter(mine)))) is not None:
            account.owner_id = owner
            changed += 1
    session.flush()
    return changed


def set_primary(session: Session, person: Person) -> None:
    """Make `person` the one primary household member ("you"): the others stop being primary, and nobody
    else keeps the relation `self`. Caller commits."""
    session.execute(update(Person).where(Person.id != person.id).values(is_primary=False))
    others = (Person.id != person.id) & (Person.relation == Relation.SELF)
    session.execute(update(Person).where(others).values(relation=Relation.OTHER))
    session.flush()
    person.is_primary = True
    person.relation = Relation.SELF
