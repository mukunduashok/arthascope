from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Account, CashTransaction, Category, Merchant
from app.db.session import get_session
from app.domain import categorize
from app.main import app
from app.parsers import fincoach

CATEGORIES = ["Food & Dining", "Groceries", "Withdrawal", "Deposit", "Health & Fitness", "Income"]


@pytest.fixture
def cats(session: Session) -> dict[str, int]:
    for name in CATEGORIES:
        session.add(Category(name=name, kind="income" if name in ("Income", "Deposit") else "expense"))
    session.flush()
    return {c.name: c.id for c in session.scalars(select(Category))}


@pytest.fixture
def acct(session: Session) -> int:
    a = Account(kind="savings", name="HDFC", identifier="4321", details={})
    session.add(a)
    session.flush()
    return a.id


def txn(
    s: Session,
    account_id: int,
    amount: str,
    cp: str | None = None,
    vpa: str | None = None,
    method: str | None = None,
    on: date = date(2026, 11, 1),
) -> CashTransaction:
    t = CashTransaction(
        account_id=account_id,
        occurred_on=on,
        amount=Decimal(amount),
        counterparty=cp,
        counterparty_vpa=vpa,
        payment_method=method,
        description=cp or "",
    )
    s.add(t)
    s.flush()
    return t


def test_merchant_key_prefers_readable_vpa() -> None:
    assert categorize.merchant_key(
        CashTransaction(counterparty="Kabeer Stores", counterparty_vpa="*****x@ptyes")
    ) == ("name:KABEER STORES", "Kabeer Stores")
    assert categorize.merchant_key(
        CashTransaction(counterparty="Kabeer", counterparty_vpa="kabeer@okaxis")
    ) == ("vpa:kabeer@okaxis", "Kabeer")
    assert categorize.merchant_key(CashTransaction(counterparty="1234567890")) is None


def test_refresh_links_merchants_and_applies_rules(session: Session, cats: dict[str, int], acct: int) -> None:
    swiggy1 = txn(session, acct, "-250", "SWIGGY")
    swiggy2 = txn(session, acct, "-300", "Swiggy")
    atm = txn(session, acct, "-2000", "CHENNAI at X", method="atm")
    cdm = txn(session, acct, "3000", "Sometown via Cash Deposit Machine", method="cash")
    unknown = txn(session, acct, "-99", "KABEER")

    stats = categorize.refresh(session)

    assert swiggy1.merchant_id == swiggy2.merchant_id is not None
    assert [t.category_id for t in (swiggy1, atm, cdm, unknown)] == [
        cats["Food & Dining"],
        cats["Withdrawal"],
        cats["Deposit"],
        None,
    ]
    assert swiggy1.category_source == "rule"
    assert (stats.categorised, stats.uncategorised) == (4, 1)


def test_incremental_refresh_only_tries_rows_without_a_category(
    session: Session, cats: dict[str, int], acct: int
) -> None:
    done = txn(session, acct, "-250", "SWIGGY")
    categorize.refresh(session)
    done.category_id = cats["Groceries"]  # a later rule change must not be applied by an incremental run
    new = txn(session, acct, "-300", "Zomato")

    stats = categorize.refresh(session, full=False)

    assert (done.category_id, new.category_id) == (cats["Groceries"], cats["Food & Dining"])
    assert stats.categorised == 1
    categorize.refresh(session)  # a full run revisits automatic categories
    assert done.category_id == cats["Food & Dining"]


def test_your_choice_is_remembered_for_the_merchant_and_never_overwritten(
    session: Session, cats: dict[str, int], acct: int
) -> None:
    a, b, c = (txn(session, acct, x, "KABEER") for x in ("-99", "-120", "-50"))
    categorize.refresh(session)
    categorize.set_category(session, c, cats["Health & Fitness"], apply_to_merchant=False)  # one-off choice

    changed = categorize.set_category(session, a, cats["Groceries"], apply_to_merchant=True)
    categorize.refresh(session)

    assert changed == 1
    assert (b.category_id, b.category_source) == (cats["Groceries"], "merchant")
    assert (c.category_id, c.category_source) == (cats["Health & Fitness"], "user")
    assert session.scalars(select(Merchant.category_id)).one() == cats["Groceries"]
    new = txn(session, acct, "-75", "Kabeer")  # next month: merchant memory applies
    categorize.refresh(session)
    assert new.category_id == cats["Groceries"]


CSV = """Date,Description,Amount,Type,Category,Account,Merchant,Tags
"2026-11-01T10:22","UPI payment to KABEER",-99,"expense","Groceries","HDFC","Kabeer Provisions",""
"2026-11-02T09:00","UPI payment to KABEER",-120,"expense","Groceries","HDFC","Kabeer Provisions",""
"2026-11-03T09:00","Lunch",-200,"expense","Food & Dining","HDFC","Cafe",""
"2026-11-03T13:00","Lunch",-200,"expense","Food & Dining","HDFC","Cafe",""
"2026-11-04T09:00","Gift",-500,"expense","Gift","HDFC","",""
"oops","broken",x,"","","","",""
"""


def test_fincoach_import_learns_categories_and_names(
    session: Session, cats: dict[str, int], acct: int
) -> None:
    k1 = txn(session, acct, "-99", "KABEER", on=date(2026, 11, 1))
    k2 = txn(session, acct, "-120", "KABEER", on=date(2026, 11, 2))
    later = txn(session, acct, "-60", "KABEER", on=date(2026, 11, 20))  # not in the export
    txn(session, acct, "-200", "CAFE A", on=date(2026, 11, 3))
    txn(session, acct, "-200", "CAFE B", on=date(2026, 11, 3))  # two same-day same-amount: ambiguous

    stats = fincoach.import_csv(session, CSV)

    assert stats == {"rows": 5, "matched": 2, "ambiguous": 2, "unmatched": 1, "merchants_learned": 1}
    assert (k1.category_source, k2.category_id) == ("import", cats["Groceries"])
    assert (later.category_id, later.category_source) == (cats["Groceries"], "merchant")
    assert session.get_one(Merchant, k1.merchant_id).display_name == "Kabeer Provisions"
    assert "Gift" in {c.name for c in session.scalars(select(Category))}  # categories from the export


def test_spending_api(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as s:
        a = Account(kind="savings", name="HDFC", identifier="1", details={})
        s.add_all([a, Category(name="Groceries", kind="expense")])
        s.flush()
        t = txn(s, a.id, "-99", "KABEER")
        s.commit()
        txn_id = t.id

    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            assert [
                x["id"] for x in client.get("/api/transactions", params={"uncategorised": True}).json()
            ] == [txn_id]
            cats = {c["name"]: c["id"] for c in client.get("/api/categories").json()}
            ok = client.put(f"/api/transactions/{txn_id}/category", json={"category_id": cats["Groceries"]})
            assert ok.status_code == 200
            assert (
                client.put(f"/api/transactions/{txn_id}/category", json={"category_id": 999}).status_code
                == 422
            )
            assert client.put("/api/transactions/999/category", json={"category_id": None}).status_code == 404
            assert client.get("/api/transactions", params={"uncategorised": True}).json() == []
            up = client.post(
                "/api/categories/import-fincoach", files={"file": ("x.csv", CSV.encode(), "text/csv")}
            )
            assert up.status_code == 200 and up.json()["rows"] == 5
    finally:
        app.dependency_overrides.clear()


def test_category_counts_leave_out_deleted_transactions(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as s:
        a = Account(kind="savings", name="HDFC", identifier="1", details={})
        groceries = Category(name="Groceries", kind="expense")
        s.add_all([a, groceries])
        s.flush()
        kept = txn(s, a.id, "-10", "KABEER")
        removed = txn(s, a.id, "-20", "KABEER")
        kept.category_id = removed.category_id = groceries.id
        removed.deleted_at = datetime(2026, 11, 2, tzinfo=UTC)
        s.commit()

    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            counts = {c["name"]: c["transactions"] for c in client.get("/api/categories").json()}
    finally:
        app.dependency_overrides.clear()
    assert counts == {"Groceries": 1}
