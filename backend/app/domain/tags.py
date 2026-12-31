"""Tags: the user's own labels on transactions (#online, #trip-munnar), beside the one category."""

from collections.abc import Collection

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import Account, CashTransaction, CashTransactionTag, Tag

NAME_LENGTH = 50  # the column's
MAX_PER_TRANSACTION = 10


class NameTakenError(ValueError):
    """Another tag has this name (names differing only in case are the same tag)."""


class UnknownTagError(ValueError):
    """A tag id that does not exist."""


def clean_name(raw: str) -> str:
    """ "  #Trip Munnar " → "Trip-Munnar": no leading #, and spaces become hyphens so a tag is one word."""
    return "-".join(raw.strip().lstrip("#").split())


def _check_free(session: Session, name: str, *, except_id: int | None = None) -> None:
    # Lower-cased by the database on both sides, exactly as the unique index compares names.
    taken = session.scalar(select(Tag.id).where(func.lower(Tag.name) == func.lower(name)))
    if taken is not None and taken != except_id:
        raise NameTakenError(name)


def create(session: Session, name: str) -> Tag:
    _check_free(session, name)
    tag = Tag(name=name)
    session.add(tag)
    session.flush()
    return tag


def rename(session: Session, tag: Tag, name: str) -> None:
    """The name is the tag's, so every transaction carrying it shows the new one."""
    _check_free(session, name, except_id=tag.id)
    tag.name = name
    session.flush()


def remove(session: Session, tag: Tag) -> None:
    """Deletes the tag; the database takes it off every transaction (ON DELETE CASCADE)."""
    session.delete(tag)
    session.flush()


def set_tags(session: Session, txn: CashTransaction, tag_ids: Collection[int]) -> list[Tag]:
    """Replace the transaction's tags with these; returns them by name."""
    wanted = set(tag_ids)
    tags = session.scalars(select(Tag).where(Tag.id.in_(wanted)).order_by(func.lower(Tag.name))).all()
    if len(tags) != len(wanted):
        raise UnknownTagError
    session.execute(delete(CashTransactionTag).where(CashTransactionTag.cash_transaction_id == txn.id))
    session.add_all(CashTransactionTag(cash_transaction_id=txn.id, tag_id=tag.id) for tag in tags)
    session.flush()
    return list(tags)


def usage(session: Session, *, owner_id: int | None) -> list[tuple[Tag, int]]:
    """Every tag by name with how many transactions carry it (of one person's accounts when `owner_id` is
    given). Deleted transactions are not counted."""
    counted = (
        select(CashTransactionTag.tag_id, func.count().label("transactions"))
        .join(CashTransaction, CashTransaction.id == CashTransactionTag.cash_transaction_id)
        .where(CashTransaction.deleted_at.is_(None))
        .group_by(CashTransactionTag.tag_id)
    )
    if owner_id is not None:
        counted = counted.join(Account, Account.id == CashTransaction.account_id).where(
            Account.owner_id == owner_id
        )
    counts = counted.subquery()
    rows = session.execute(
        select(Tag, func.coalesce(counts.c.transactions, 0))
        .outerjoin(counts, counts.c.tag_id == Tag.id)
        .order_by(func.lower(Tag.name))
    )
    return [(tag, count) for tag, count in rows]
