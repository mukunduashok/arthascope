from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Account, CashTransaction, Category, Institution, Instrument, InvestmentTransaction
from app.db.session import get_session
from app.domain import transfers
from app.main import app


@pytest.fixture
def world(session: Session) -> dict[str, int]:
    return make_world(session)


def make_world(session: Session) -> dict[str, int]:
    hdfc, sbi = Institution(name="HDFC BANK", kind="bank"), Institution(name="SBI", kind="bank")
    session.add_all([hdfc, sbi])
    session.flush()
    accts = {
        "hdfc": Account(kind="savings", name="HDFC", identifier="2201", institution_id=hdfc.id, details={}),
        "sbi": Account(kind="savings", name="SBI", identifier="2205", institution_id=sbi.id, details={}),
        "icici": Account(kind="savings", name="ICICI", identifier="209", details={}),
        "card": Account(
            kind="credit_card", name="HDFC card", identifier="2203", institution_id=hdfc.id, details={}
        ),
        "folio": Account(kind="mf_folio", name="Folio", identifier="F1", details={}),
    }
    cats = {
        n: Category(name=n, kind=k)
        for n, k in [
            ("Transfer", "transfer"),
            ("Investment", "investment"),
            ("Income", "income"),
            ("Groceries", "expense"),
            ("Bills & Utilities", "expense"),
        ]
    }
    session.add_all([*accts.values(), *cats.values()])
    session.flush()
    return {**{k: a.id for k, a in accts.items()}, **{k: c.id for k, c in cats.items()}}


def cash(
    s: Session,
    account: int,
    amount: str,
    on: int,
    cp: str = "",
    source: str | None = None,
    category: int | None = None,
) -> CashTransaction:
    t = CashTransaction(
        account_id=account,
        occurred_on=date(2026, 11, on),
        amount=Decimal(amount),
        counterparty=cp,
        description=cp,
        category_source=source,
        category_id=category,
    )
    s.add(t)
    s.flush()
    return t


def test_detection_rules(session: Session, world: dict[str, int]) -> None:
    fund = Instrument(kind="mutual_fund", name="Flexi", isin="INF000000001", asset_class="equity", terms={})
    session.add(fund)
    session.flush()
    sip = [
        InvestmentTransaction(
            account_id=world["folio"],
            instrument_id=fund.id,
            trade_date=date(2026, 11, 10),
            kind=k,
            amount=Decimal(a),
        )
        for k, a in (("sip", "-4999.75"), ("tax", "-0.25"))
    ]
    session.add_all(sip)
    nach = cash(session, world["sbi"], "-5000", 7, "NACH")
    to_sbi = cash(session, world["hdfc"], "-35000", 3, "the account ending xxxxxxxx2205")
    to_icici = cash(session, world["hdfc"], "-50000", 3, "the account ending xxxxxxxx0209")
    to_friend = cash(session, world["hdfc"], "-2500", 3, "the account ending xxxxxxxx2211")
    card_bill = cash(
        session,
        world["hdfc"],
        "-87299",
        3,
        "Credit Card Payment done using HDFC Bank Online Banking",
        source="import",
        category=world["Bills & Utilities"],
    )
    out = cash(session, world["sbi"], "-7000", 20, "Transferred to X")
    back = cash(session, world["icici"], "7000", 21, "Deposit")
    mine = cash(
        session,
        world["hdfc"],
        "-1200",
        21,
        "the account ending xxxx2205",
        source="user",
        category=world["Groceries"],
    )

    stats = transfers.detect(session)

    assert stats == transfers.Stats(investments=1, named_accounts=2, card_bills=1, pairs=1)
    assert nach.category_id == world["Investment"] and all(i.cash_transaction_id == nach.id for i in sip)
    assert (to_sbi.counter_account_id, to_icici.counter_account_id) == (world["sbi"], world["icici"])
    assert to_friend.category_source is None  # not your account
    assert (card_bill.category_id, card_bill.counter_account_id) == (world["Transfer"], world["card"])
    assert (out.counter_account_id, back.counter_account_id) == (world["icici"], world["sbi"])
    assert (mine.category_id, mine.counter_account_id) == (world["Groceries"], None)  # your choice stays
    assert transfers.detect(session) == transfers.Stats(0, 0, 0, 0)  # idempotent


def test_detection_with_a_start_date_ignores_older_transactions(
    session: Session, world: dict[str, int]
) -> None:
    old = cash(session, world["hdfc"], "-35000", 3, "the account ending xxxxxxxx2205")
    recent = cash(session, world["hdfc"], "-50000", 20, "the account ending xxxxxxxx0209")

    assert transfers.detect(session, since=date(2026, 11, 10)).named_accounts == 1
    assert (old.counter_account_id, recent.counter_account_id) == (None, world["icici"])
    assert transfers.detect(session).named_accounts == 1  # without it, the whole history is matched
    assert old.counter_account_id == world["sbi"]


def test_ambiguous_pairs_are_not_linked(session: Session, world: dict[str, int]) -> None:
    a = cash(session, world["sbi"], "-7000", 20)
    cash(session, world["icici"], "7000", 21)
    cash(session, world["hdfc"], "7000", 20)  # two possible credits
    transfers.detect(session)
    assert a.counter_account_id is None


def test_spending_summary(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as s:
        ids = make_world(s)
        cash(s, ids["hdfc"], "290000", 30, "Salary", source="rule", category=ids["Income"])
        cash(s, ids["hdfc"], "-1000", 5, "Kabeer", source="rule", category=ids["Groceries"])
        cash(s, ids["hdfc"], "200", 6, "Refund", source="rule", category=ids["Groceries"])
        cash(s, ids["card"], "-500", 7, "Unknown shop")
        # Seen from both sides: counts once.
        cash(
            s, ids["hdfc"], "-50000", 3, "to ICICI", source="match", category=ids["Transfer"]
        ).counter_account_id = ids["icici"]
        cash(
            s, ids["icici"], "50000", 4, "from HDFC", source="match", category=ids["Transfer"]
        ).counter_account_id = ids["hdfc"]
        cash(s, ids["hdfc"], "-87299", 3, "Credit Card Payment", source="match", category=ids["Transfer"])
        cash(s, ids["hdfc"], "-2500", 3, "to a friend", source="import", category=ids["Transfer"])
        cash(s, ids["sbi"], "-5000", 7, "NACH", source="match", category=ids["Investment"])
        cash(
            s, ids["hdfc"], "-999", 1, "October", source="rule", category=ids["Groceries"]
        ).occurred_on = date(2026, 10, 31)
        s.commit()

    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            body = client.get("/api/spending/summary", params={"month": "2026-11"}).json()
            assert client.get("/api/spending/summary", params={"month": "Nov"}).status_code == 422
    finally:
        app.dependency_overrides.clear()

    assert {k: Decimal(body[k]) for k in ("income", "spending", "net")} == {
        "income": Decimal(290000),
        "spending": Decimal(1300),
        "net": Decimal(288700),
    }
    assert Decimal(body["savings_rate_pct"]) == Decimal("99.6")
    assert [(c["category"], Decimal(c["amount"])) for c in body["spending_by_category"]] == [
        ("Groceries", Decimal(800)),
        (None, Decimal(500)),  # uncategorised
    ]
    assert {k: Decimal(v) for k, v in body["left_out"].items()} == {
        "own_transfers": Decimal(50000),
        "card_payments": Decimal(87299),
        "sent_to_others": Decimal(2500),
        "received_from_others": Decimal(0),
        "invested_net": Decimal(5000),
    }


def test_same_amount_sips_days_apart_take_the_nearest_debit(session: Session, world: dict[str, int]) -> None:
    funds = [
        Instrument(kind="mutual_fund", name=n, isin=f"INF00000000{i}", asset_class="equity", terms={})
        for i, n in enumerate(("Navi", "PPFAS"))
    ]
    session.add_all(funds)
    session.flush()
    for fund, day in zip(funds, (7, 12), strict=True):
        session.add_all(
            [
                InvestmentTransaction(
                    account_id=world["folio"],
                    instrument_id=fund.id,
                    trade_date=date(2026, 10, day),
                    kind=k,
                    amount=Decimal(a),
                )
                for k, a in (("sip", "-4999.75"), ("tax", "-0.25"))
            ]
        )
    first = cash(session, world["sbi"], "-5000", 7, "NACH")
    first.occurred_on = date(2026, 10, 7)
    second = cash(session, world["sbi"], "-5000", 10, "NACH")
    second.occurred_on = date(2026, 10, 10)
    session.flush()

    assert transfers.detect(session).investments == 2
    links = {i.instrument_id: i.cash_transaction_id for i in session.query(InvestmentTransaction)}
    assert (links[funds[0].id], links[funds[1].id]) == (first.id, second.id)
