from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.analytics import spending
from app.db.enums import CategorySource
from app.db.models import Account, CashTransaction, Category, Instrument, InvestmentTransaction, Merchant
from app.db.session import get_session
from app.domain import categorize, category_suggest
from app.domain.categorize import CategoryScope
from app.main import app
from app.parsers import fincoach

THIS, PAST, FUTURE, ALL = CategoryScope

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
    categorize.set_category(session, c, cats["Health & Fitness"], scope=THIS)  # one-off choice

    changed = categorize.set_category(session, a, cats["Groceries"], scope=ALL)
    categorize.refresh(session)

    assert changed == 1
    assert (b.category_id, b.category_source) == (cats["Groceries"], "merchant")
    assert (c.category_id, c.category_source) == (cats["Health & Fitness"], "user")
    assert session.scalars(select(Merchant.category_id)).one() == cats["Groceries"]
    new = txn(session, acct, "-75", "Kabeer")  # next month: merchant memory applies
    categorize.refresh(session)
    assert new.category_id == cats["Groceries"]


def three_by_one_merchant(session: Session, acct: int) -> tuple[CashTransaction, ...]:
    rows = tuple(
        txn(session, acct, "-99", "KABEER", on=date(2026, 11, day)) for day in (1, 10, 20)
    )  # past, the one you change, future
    categorize.refresh(session)
    return rows


def test_this_scope_changes_only_the_transaction_and_teaches_nothing(
    session: Session, cats: dict[str, int], acct: int
) -> None:
    past, mid, future = three_by_one_merchant(session, acct)

    changed = categorize.set_category(session, mid, cats["Groceries"], scope=THIS)
    categorize.refresh(session)

    assert changed == 0
    assert (past.category_id, future.category_id) == (None, None)
    assert session.scalars(select(Merchant.category_id)).one() is None


def test_past_scope_changes_earlier_transactions_only(
    session: Session, cats: dict[str, int], acct: int
) -> None:
    past, mid, future = three_by_one_merchant(session, acct)

    changed = categorize.set_category(session, mid, cats["Groceries"], scope=PAST)
    categorize.refresh(session)  # must not undo it
    newer = txn(session, acct, "-75", "Kabeer", on=date(2026, 12, 1))
    categorize.refresh(session)

    assert changed == 1
    assert (past.category_id, past.category_source) == (cats["Groceries"], "user")
    assert (future.category_id, newer.category_id) == (None, None)
    assert session.scalars(select(Merchant.category_id)).one() is None


def test_future_scope_applies_from_this_date_even_to_later_backfilled_rows(
    session: Session, cats: dict[str, int], acct: int
) -> None:
    past, mid, future = three_by_one_merchant(session, acct)

    changed = categorize.set_category(session, mid, cats["Groceries"], scope=FUTURE)
    categorize.refresh(session)
    newer = txn(session, acct, "-75", "Kabeer", on=date(2026, 12, 1))
    older = txn(session, acct, "-60", "Kabeer", on=date(2026, 10, 1))  # backfilled after the choice
    categorize.refresh(session)

    assert changed == 1
    assert (future.category_id, future.category_source) == (cats["Groceries"], "merchant")
    assert newer.category_id == cats["Groceries"]
    assert (past.category_id, older.category_id) == (None, None)


def test_future_scope_keeps_what_earlier_transactions_got_from_the_merchant(
    session: Session, cats: dict[str, int], acct: int
) -> None:
    past, mid, future = three_by_one_merchant(session, acct)
    categorize.set_category(session, past, cats["Groceries"], scope=ALL)  # past, mid, future follow

    categorize.set_category(session, mid, cats["Food & Dining"], scope=FUTURE)
    categorize.refresh(session)

    assert past.category_id == cats["Groceries"]  # the choice you made for it, not lost to the new one
    assert (future.category_id, future.category_source) == (cats["Food & Dining"], "merchant")


def test_all_scope_resets_a_date_limited_memory(session: Session, cats: dict[str, int], acct: int) -> None:
    past, mid, future = three_by_one_merchant(session, acct)
    categorize.set_category(session, mid, cats["Groceries"], scope=FUTURE)

    categorize.set_category(session, mid, cats["Food & Dining"], scope=ALL)

    assert past.category_id == future.category_id == cats["Food & Dining"]
    assert session.scalars(select(Merchant.category_from)).one() is None


def test_category_endpoint_takes_a_scope_and_defaults_to_this(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as s:
        a = Account(kind="savings", name="HDFC", identifier="1", details={})
        groceries = Category(name="Groceries", kind="expense")
        s.add_all([a, groceries])
        s.flush()
        rows = three_by_one_merchant(s, a.id)
        s.commit()
        first, middle, last, groceries_id = rows[0].id, rows[1].id, rows[2].id, groceries.id

    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    def put(txn_id: int, **body: object) -> dict[str, int] | int:
        r = client.put(f"/api/transactions/{txn_id}/category", json={"category_id": groceries_id, **body})
        return r.json() if r.status_code == 200 else r.status_code

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            assert put(middle, scope="all") == {"other_transactions_updated": 2}
            assert put(first) == {"other_transactions_updated": 0}  # default: only this one
            assert put(last, scope="sometimes") == 422
    finally:
        app.dependency_overrides.clear()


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


def test_delete_transaction_hides_it_everywhere_and_frees_its_investments(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as s:
        a = Account(kind="savings", name="HDFC", identifier="1", details={})
        s.add(a)
        s.flush()
        gone, kept = txn(s, a.id, "-10", "KABEER"), txn(s, a.id, "-20", "KABEER")
        fund = Instrument(kind="mutual_fund", name="Fund", asset_class="equity", terms={})
        s.add(fund)
        s.flush()
        sip = InvestmentTransaction(
            account_id=a.id,
            instrument_id=fund.id,
            trade_date=date(2026, 11, 1),
            kind="buy",
            amount=Decimal(10),
            cash_transaction_id=gone.id,
        )
        s.add(sip)
        s.commit()
        gone_id, kept_id, sip_id = gone.id, kept.id, sip.id

    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            assert client.delete(f"/api/transactions/{gone_id}").status_code == 204
            assert client.delete(f"/api/transactions/{gone_id}").status_code == 404  # already deleted
            assert client.put(f"/api/transactions/{gone_id}/notes", json={"notes": "x"}).status_code == 404
            assert client.delete("/api/transactions/999").status_code == 404
            assert [t["id"] for t in client.get("/api/transactions").json()] == [kept_id]
            assert client.get("/api/transactions/summary").json()["money_out"] == "20.00"
    finally:
        app.dependency_overrides.clear()
    with session_factory() as s:
        assert s.get_one(InvestmentTransaction, sip_id).cash_transaction_id is None


def test_a_transaction_marked_not_counted_leaves_the_reports_but_not_the_list(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as s:
        a = Account(kind="savings", name="HDFC", identifier="1", details={})
        s.add(a)
        s.flush()
        voucher, lunch = txn(s, a.id, "-10000", "AMAZON PAY"), txn(s, a.id, "-200", "CAFE")
        s.commit()
        voucher_id, lunch_id = voucher.id, lunch.id

    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            put = client.put(f"/api/transactions/{voucher_id}/excluded", json={"excluded": True})
            assert put.json() == {"excluded": True}
            assert client.put("/api/transactions/999/excluded", json={"excluded": True}).status_code == 404
            listed = {t["id"]: t["excluded"] for t in client.get("/api/transactions").json()}
            assert listed == {voucher_id: True, lunch_id: False}
            summary = client.get("/api/transactions/summary").json()
            assert (summary["money_out"], summary["moved"]) == ("10200.00", "10000.00")
    finally:
        app.dependency_overrides.clear()
    with session_factory() as s:
        month = spending.month_summary(s, date(2026, 11, 1))
        assert month.spending == Decimal(200)
        s.get_one(CashTransaction, voucher_id).exclude_from_reports = False
        assert spending.month_summary(s, date(2026, 11, 1)).spending == Decimal(10200)


def test_suggestions_vote_once_per_merchant_and_abstain_on_split_or_weak_matches() -> None:
    food, groceries = 10, 20
    texts = {
        1: {"swiggy", "food"},
        2: {"swiggy", "instamart"},
        6: {"swiggy", "genie"},
        3: {"metro"},
        4: {"metro"},
        5: {"uber"},
    }
    labels = {1: food, 2: food, 6: groceries, 3: food, 4: groceries, 5: food}
    matcher = category_suggest.Matcher(texts, labels)

    suggestion = matcher.suggest({"swiggy"}, min_score=0.2)  # two Food merchants outvote one Groceries
    assert suggestion is not None and suggestion.category_id == food
    assert matcher.suggest({"metro"}, min_score=0.2) is None  # neighbours disagree
    assert matcher.suggest({"zepto"}, min_score=0.2) is None  # nothing similar
    assert matcher.suggest({"swiggy"}, min_score=0.9) is None  # too weak
    assert matcher.suggest(texts[5], min_score=0.2, exclude=5) is None  # never its own example


def test_evaluate_holds_out_each_labelled_merchant(session: Session, cats: dict[str, int], acct: int) -> None:
    def labelled(cp: str, category: str, source: CategorySource = CategorySource.USER) -> None:
        t = txn(session, acct, "-100", cp)
        t.category_id, t.category_source = cats[category], source

    labelled("Apollo Pharmacy", "Health & Fitness")
    labelled("Apollo Pharmacy Store", "Health & Fitness", CategorySource.IMPORT)
    labelled("Fresh Mart", "Groceries")
    labelled("Apollo Clinic", "Groceries", CategorySource.RULE)  # not a human label
    txn(session, acct, "-100", "Apollo Pharmacy Hsr")  # uncategorised
    txn(session, acct, "-100", "Apollo Pharmacy Hsr").deleted_at = datetime.now(UTC)
    categorize.link_merchants(session, session.scalars(select(CashTransaction)).all())
    session.flush()

    e = category_suggest.evaluate(session)

    assert (e.labelled_merchants, e.eligible_rows, e.eligible_merchants) == (3, 1, 1)
    # The two pharmacies suggest each other's category; Fresh Mart has nothing similar.
    assert {(r.suggested, r.correct, r.eligible_rows_covered) for r in e.results} == {(2, 2, 1)}
    assert e.confusions == []
