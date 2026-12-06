"""Data-model rules that the database itself must enforce (see docs/design/02-data-model.md)."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.enums import AccountKind, AssetClass, DocumentKind, GoalKind, InstrumentKind, Relation
from app.db.models import (
    Account,
    CashTransaction,
    Chunk,
    Document,
    Goal,
    GoalLink,
    Instrument,
    Person,
    Tag,
    Valuation,
)


def add_account(session: Session) -> Account:
    account = Account(kind=AccountKind.SAVINGS, name="HDFC Savings", identifier="XX4321")
    session.add(account)
    session.flush()
    return account


def test_merge_sql_moves_every_foreign_key_that_points_at_an_account() -> None:
    from app.db.base import Base
    from app.domain.accounts import MERGE_SQL

    sql = " ".join(MERGE_SQL)
    for table in Base.metadata.tables.values():
        for fk in table.foreign_keys:
            if fk.column.table.name == "account" and table.name != "account":
                move = f"UPDATE {table.name} SET {fk.parent.name} = :dst"  # noqa: S608
                drop = f"DELETE FROM {table.name} WHERE {fk.parent.name} = :src"  # noqa: S608
                assert move in sql or drop in sql, f"MERGE_SQL ignores {table.name}.{fk.parent.name}"


def test_same_dedupe_key_cannot_be_imported_twice_but_manual_rows_can(session: Session) -> None:
    acc = add_account(session)
    row = {"account_id": acc.id, "occurred_on": date(2026, 11, 1), "amount": Decimal("-100")}
    session.add_all([CashTransaction(**row), CashTransaction(**row)])  # manual: no dedupe key
    session.add(CashTransaction(**row, dedupe_key="utr:634512987654"))
    session.flush()

    session.add(CashTransaction(**row, dedupe_key="utr:634512987654"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_one_cash_valuation_per_account_per_day(session: Session) -> None:
    acc = add_account(session)
    session.add(Valuation(as_of=date(2026, 11, 29), account_id=acc.id, value=Decimal(1)))
    session.flush()

    session.add(Valuation(as_of=date(2026, 11, 29), account_id=acc.id, value=Decimal(2)))
    with pytest.raises(IntegrityError):
        session.flush()


def test_tag_names_are_unique_ignoring_case(session: Session) -> None:
    session.add(Tag(name="Travel"))
    session.flush()
    session.add(Tag(name="travel"))
    with pytest.raises(IntegrityError):
        session.flush()


def test_only_one_primary_person(session: Session) -> None:
    session.add_all(
        [
            Person(name="A", relation=Relation.SELF, is_primary=True),
            Person(name="B", relation=Relation.SPOUSE),
        ]
    )
    session.flush()
    session.add(Person(name="C", relation=Relation.OTHER, is_primary=True))
    with pytest.raises(IntegrityError):
        session.flush()


def test_new_kinds_need_no_migration(session: Session) -> None:
    acc = add_account(session)
    session.execute(text("UPDATE account SET kind = 'a_future_kind' WHERE id = :id"), {"id": acc.id})


def test_goal_link_share_must_be_a_valid_percentage(session: Session) -> None:
    acc = add_account(session)
    goal = Goal(kind=GoalKind.HOUSE, name="House", target_amount=Decimal(5_000_000))
    session.add(goal)
    session.flush()
    session.add(GoalLink(goal_id=goal.id, account_id=acc.id, share_pct=Decimal(120)))
    with pytest.raises(IntegrityError):
        session.flush()


def test_instrument_terms_and_private_assets(session: Session) -> None:
    fd = Instrument(
        kind=InstrumentKind.FIXED_DEPOSIT,
        name="HDFC FD",
        asset_class=AssetClass.DEBT,
        is_private=True,
        maturity_date=date(2028, 2, 12),
        terms={"rate_pct": "7.1", "compounding": "quarterly"},
    )
    session.add(fd)
    session.flush()
    assert (
        session.scalar(select(Instrument.terms["compounding"].astext).where(Instrument.id == fd.id))
        == "quarterly"
    )


def test_chunks_support_any_embedding_size_and_keyword_search(session: Session) -> None:
    doc = Document(kind=DocumentKind.NOTE, title="Notes", content_hash="h1")
    session.add(doc)
    session.flush()
    session.add_all(
        [
            Chunk(
                document_id=doc.id,
                ordinal=0,
                content="Rebalance equity",
                embedding=[1, 0, 0],
                embedding_model="m3",
            ),
            Chunk(
                document_id=doc.id,
                ordinal=1,
                content="Gold allocation",
                embedding=[0, 1, 0],
                embedding_model="m3",
            ),
            Chunk(
                document_id=doc.id, ordinal=2, content="Other model", embedding=[1, 0], embedding_model="m2"
            ),
        ]
    )
    session.flush()

    nearest = session.scalar(
        select(Chunk.content)
        .where(Chunk.embedding_model == "m3")
        .order_by(Chunk.embedding.cosine_distance([0.9, 0.1, 0]))
        .limit(1)
    )
    assert nearest == "Rebalance equity"
    keyword = session.scalars(
        select(Chunk.content).where(Chunk.tsv.match("allocations", postgresql_regconfig="english"))
    ).all()
    assert keyword == ["Gold allocation"]  # english stemming matches plural to singular
