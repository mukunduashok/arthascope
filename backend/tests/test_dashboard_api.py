import io
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pdfplumber
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.analytics import export, recurring
from app.analytics.cards import cycle_bounds
from app.analytics.spending import month_start
from app.core.time import IST
from app.db.base import Source
from app.db.enums import Frequency, RecurringKind
from app.db.models import (
    Account,
    BalanceSnapshot,
    CashTransaction,
    EmailSource,
    GmailAccount,
    Person,
    ProcessedEmail,
    RecurringItem,
)
from app.db.session import get_session
from app.domain import recurring as schedule
from app.main import app
from app.web import mount_ui
from tests.test_transfers import cash, make_world


@pytest.fixture
def api(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_spending_trend_counts_like_the_summary_and_fills_empty_months(
    api: TestClient, session: Session
) -> None:
    ids = make_world(session)
    this_month = datetime.now(IST).date().replace(day=1)
    last_month = (this_month - date.resolution).replace(day=1)
    cash(session, ids["hdfc"], "1000", 1, "Salary", category=ids["Income"]).occurred_on = this_month
    cash(session, ids["hdfc"], "-300", 1, "Shop", category=ids["Groceries"]).occurred_on = this_month
    cash(session, ids["hdfc"], "-50000", 1, "to ICICI", category=ids["Transfer"]).occurred_on = this_month
    cash(session, ids["sbi"], "-200", 1, "Old shop").occurred_on = last_month
    session.commit()

    body = api.get("/api/spending/trend", params={"months": 3}).json()

    assert [(m["month"], Decimal(m["income"]), Decimal(m["spending"])) for m in body[1:]] == [
        (last_month.strftime("%Y-%m"), Decimal(0), Decimal(200)),
        (this_month.strftime("%Y-%m"), Decimal(1000), Decimal(300)),
    ]
    assert Decimal(body[0]["spending"]) == 0 and len(body) == 3
    assert api.get("/api/spending/trend", params={"months": 0}).status_code == 422


def test_spending_insight_compares_last_month_with_the_three_before_it(
    api: TestClient, session: Session
) -> None:
    ids = make_world(session)
    today = datetime.now(IST).date()
    last = month_start(today, 1)

    def spend(back: int, amount: str, category: str | None = None) -> CashTransaction:
        t = cash(session, ids["hdfc"], amount, 1, "x", category=ids[category] if category else None)
        t.occurred_on = month_start(last, back) + timedelta(days=5)
        return t

    for back in (1, 2, 3):
        spend(back, "-300", "Groceries")
    spend(3, "-100", "Bills & Utilities")
    spend(0, "-650", "Groceries")
    spend(0, "50", "Groceries")  # refund
    spend(0, "-40")
    spend(0, "-50000", "Transfer")
    spend(0, "-999", "Groceries").deleted_at = datetime.now(UTC)
    spend(0, "-888", "Groceries").exclude_from_reports = True
    session.commit()

    short = api.get("/api/spending/insight").json()
    assert short["baseline"] is None and Decimal(short["categories"][1]["baseline"]) == 0

    spend(4, "-1")  # history before the baseline months: now they can be compared
    me = Person(name="Me", relation="self")
    session.add(me)
    session.flush()
    session.get_one(Account, ids["hdfc"]).owner_id = me.id
    other = cash(session, ids["sbi"], "-70", 1, "y", category=ids["Groceries"])  # not my account
    other.occurred_on = last
    session.commit()
    everyone = api.get("/api/spending/insight").json()
    mine = {"owner_id": me.id}
    body = api.get("/api/spending/insight", params=mine).json()
    summary = api.get("/api/spending/summary", params={"month": body["month"], **mine}).json()

    assert Decimal(everyone["spending"]) == 710
    assert body["month"] == last.strftime("%Y-%m")
    assert body["baseline_start"] == month_start(last, 3).strftime("%Y-%m")
    assert Decimal(body["spending"]) == Decimal(summary["spending"]) == 640
    assert Decimal(body["baseline"]) == Decimal("333.33")
    assert [(c["category"], Decimal(c["amount"]), Decimal(c["baseline"])) for c in body["categories"]] == [
        ("Groceries", Decimal(600), Decimal(300)),
        (None, Decimal(40), Decimal(0)),
        ("Bills & Utilities", Decimal(0), Decimal("33.33")),
    ]


def test_recurring_due_dates_stay_until_done_and_add_up(session: Session) -> None:
    def add(
        name: str, amount: str, frequency: Frequency, due: date, anchor: date | None = None
    ) -> RecurringItem:
        item = RecurringItem(
            kind=RecurringKind.OTHER,
            name=name,
            amount=Decimal(amount),
            frequency=frequency,
            next_due_on=due,
            starts_on=anchor,
        )
        session.add(item)
        return item

    rent = add("Rent", "-20000", Frequency.MONTHLY, date(2026, 3, 31), anchor=date(2026, 1, 31))
    add("Salary", "90000", Frequency.MONTHLY, date(2026, 3, 28))
    add("Insurance", "-12000", Frequency.YEARLY, date(2026, 6, 10))
    add("Milk", "-300", Frequency.WEEKLY, date(2026, 3, 10))  # not marked done: overdue
    add("Bonus", "50000", Frequency.ONCE, date(2026, 3, 20))  # not a frequency the API offers: left out
    session.flush()

    report = recurring.recurring_report(session, date(2026, 3, 15))
    assert [(e.name, e.due_on, e.days_until) for e in report.entries] == [
        ("Milk", date(2026, 3, 10), -5),
        ("Salary", date(2026, 3, 28), 13),
        ("Rent", date(2026, 3, 31), 16),
        ("Insurance", date(2026, 6, 10), 87),
    ]
    assert (report.monthly_out, report.monthly_in) == (Decimal("22300.00"), Decimal(90000))  # 20000+1000+1300
    # Up to 14 Apr: the milk 6 times (10 Mar, overdue, to 14 Apr) and the rent; salary once
    assert (report.due_soon_out, report.due_soon_in) == (Decimal(21800), Decimal(90000))
    # Up to 31 Mar: the milk 4 times and the rent
    assert (report.pending_month_out, report.pending_month_in) == (Decimal(21200), Decimal(90000))
    # Up to 31 Dec: milk 43 times, rent 10, insurance once; salary 10 times
    assert (report.pending_year_out, report.pending_year_in) == (Decimal(224900), Decimal(900000))

    schedule.mark_done(rent)
    schedule.mark_done(rent)  # paid ahead: months still counted from 31 Jan, so 30 Apr then 31 May
    assert rent.next_due_on == date(2026, 5, 31)
    after = recurring.recurring_report(session, date(2026, 3, 15))
    assert after.pending_month_out == Decimal(1200)
    assert schedule.undo_done(rent) and rent.next_due_on == date(2026, 4, 30)
    for _ in range(3):
        assert schedule.undo_done(rent)
    assert rent.next_due_on == date(2026, 1, 31)
    assert not schedule.undo_done(rent)  # the series starts there

    leap = add("Leap", "-1", Frequency.YEARLY, date(2024, 2, 29))
    for _ in range(4):
        schedule.mark_done(leap)
    assert leap.next_due_on == date(2028, 2, 29)


def test_recurring_entries_are_added_changed_and_removed(api: TestClient, session: Session) -> None:
    ids = make_world(session)
    session.commit()
    today = datetime.now(IST).date()
    entry = {
        "name": " Rent ",
        "amount": "-20000",
        "frequency": "monthly",
        "due_on": today.isoformat(),
        "category_id": ids["Bills & Utilities"],
    }
    created = api.post("/api/recurring", json=entry)
    assert created.status_code == 201
    body = created.json()
    assert (body["name"], body["category"], body["days_until"]) == ("Rent", "Bills & Utilities", 0)
    assert api.get("/api/recurring").json()["entries"][0]["category"] == "Bills & Utilities"
    assert api.post("/api/recurring", json=entry | {"category_id": 999999}).status_code == 404

    for bad in ({"amount": "0"}, {"amount": "-1.005"}, {"frequency": "daily"}, {"name": "  "}):
        assert api.post("/api/recurring", json=entry | bad).status_code == 422
    yearly = entry | {"amount": "-21000", "frequency": "yearly"}
    changed = api.put(f"/api/recurring/{body['id']}", json=yearly | {"category_id": None}).json()
    assert (Decimal(changed["amount"]), changed["frequency"]) == (Decimal(-21000), "yearly")
    assert changed["category"] is None
    assert [e["name"] for e in api.get("/api/recurring").json()["entries"]] == ["Rent"]

    yearly_due = schedule.add_months(today, 12)
    done = api.post(f"/api/recurring/{body['id']}/done")
    assert (done.status_code, done.json()["due_on"]) == (200, yearly_due.isoformat())
    # Saving it unchanged keeps the series, so the "done" can still be undone
    unchanged = yearly | {"due_on": yearly_due.isoformat()}
    assert api.put(f"/api/recurring/{body['id']}", json=unchanged).is_success
    assert api.delete(f"/api/recurring/{body['id']}/done").json()["due_on"] == today.isoformat()
    assert api.delete(f"/api/recurring/{body['id']}/done").status_code == 409
    assert api.post("/api/recurring/999999/done").status_code == 404

    assert api.delete(f"/api/recurring/{body['id']}").status_code == 204
    assert api.get("/api/recurring").json()["entries"] == []
    assert api.put(f"/api/recurring/{body['id']}", json=entry).status_code == 404


def test_accounts_lists_open_accounts(api: TestClient, session: Session) -> None:
    make_world(session)
    session.add(Account(kind="savings", name="Old", identifier="1", closed_on=date(2025, 1, 1), details={}))
    session.commit()
    names = [a["name"] for a in api.get("/api/accounts").json()]
    assert names == sorted(names) and "Old" not in names and "HDFC" in names


def test_merge_moves_a_debit_card_account_into_its_savings_account(api: TestClient, session: Session) -> None:
    ids = make_world(session)
    phantom = Account(kind="savings", name="HDFC ••card-2210", identifier="card-2210", details={})
    session.add(phantom)
    session.flush()
    phantom_id = phantom.id
    atm = cash(session, phantom_id, "-2000", 10, "ATM")
    session.add(BalanceSnapshot(account_id=phantom_id, as_of=datetime(2026, 11, 10, tzinfo=UTC), balance=1))
    session.commit()

    cards = {a["name"]: a["is_card_only"] for a in api.get("/api/accounts").json()}
    assert (cards["HDFC ••card-2210"], cards["SBI"]) == (True, False)
    assert api.post(f"/api/accounts/{phantom_id}/merge-into/{ids['card']}").status_code == 422  # other kind
    merged = api.post(f"/api/accounts/{phantom_id}/merge-into/{ids['sbi']}")

    assert merged.status_code == 200 and merged.json()["id"] == ids["sbi"]
    session.expire_all()
    assert session.get(Account, phantom_id) is None
    assert session.get_one(CashTransaction, atm.id).account_id == ids["sbi"]
    assert session.get_one(Account, ids["sbi"]).details == {"debit_cards": ["2210"]}
    assert session.scalars(select(BalanceSnapshot.account_id)).all() == [ids["sbi"]]


def test_owners_from_people_accounts_and_mailboxes(api: TestClient, session: Session) -> None:
    ids = make_world(session)
    me = Person(name="Me", relation="other")
    spouse = Person(name="Spouse", relation="self", is_primary=True)
    box = GmailAccount(email="spouse@example.com", refresh_token_enc=b"x")
    session.add_all([me, spouse, box])
    session.flush()
    cash(session, ids["sbi"], "-10", 1, "Shop").source_ref = f"{box.id}:m1"
    for t in session.scalars(select(CashTransaction)):
        t.source = Source.GMAIL
    session.commit()

    assert api.patch(f"/api/people/{me.id}", json={"is_primary": True}).status_code == 200
    api.patch(f"/api/people/{spouse.id}", json={"relation": "spouse"})
    people = api.get("/api/people").json()
    assert [(p["name"], p["relation"], p["is_primary"]) for p in people] == [
        ("Me", "self", True),
        ("Spouse", "spouse", False),
    ]

    assigned = api.put(f"/api/gmail/accounts/{box.id}/owner", json={"owner_id": spouse.id}).json()
    assert assigned == {"accounts_assigned": 1}
    api.patch(f"/api/accounts/{ids['hdfc']}", json={"owner_id": me.id})
    owners = {a["name"]: a["owner"] for a in api.get("/api/accounts").json()}
    assert (owners["SBI"], owners["HDFC"], owners["ICICI"]) == ("Spouse", "Me", None)
    assert api.patch(f"/api/accounts/{ids['hdfc']}", json={"owner_id": 999}).status_code == 422


def test_owner_limits_every_report_to_that_persons_accounts(api: TestClient, session: Session) -> None:
    ids = make_world(session)
    me, spouse = Person(name="Me", relation="self"), Person(name="Spouse", relation="spouse")
    session.add_all([me, spouse])
    session.flush()
    for key, owner in [("hdfc", me), ("card", me), ("sbi", spouse)]:
        session.get_one(Account, ids[key]).owner_id = owner.id
    today = datetime.now(IST).date()
    for key, amount in [("hdfc", "1000"), ("card", "-300"), ("sbi", "-200"), ("icici", "-70")]:
        category = ids["Income"] if key == "hdfc" else ids["Groceries"]
        cash(session, ids[key], amount, 1, key, category=category).occurred_on = today
    for key, balance in [("hdfc", 5000), ("sbi", 700), ("icici", 90)]:
        session.add(BalanceSnapshot(account_id=ids[key], as_of=datetime.now(UTC), balance=balance))
    session.commit()
    mine = {"owner_id": me.id}

    assert {t["description"] for t in api.get("/api/transactions", params=mine).json()} == {"hdfc", "card"}
    assert len(api.get("/api/transactions").json()) == 4
    month = today.strftime("%Y-%m")
    summary = api.get("/api/spending/summary", params={"month": month, **mine}).json()
    assert (summary["income"], summary["spending"]) == ("1000.00", "300.00")
    trend = api.get("/api/spending/trend", params={"months": 1, **mine}).json()
    assert Decimal(trend[0]["spending"]) == 300
    categories = {c["name"]: c["transactions"] for c in api.get("/api/categories", params=mine).json()}
    assert categories["Groceries"] == 1
    assert Decimal(api.get("/api/networth", params=mine).json()["total"]) == 5000
    assert Decimal(api.get("/api/networth").json()["total"]) == 5790

    overview = api.get("/api/overview", params=mine).json()
    assert [(a["name"], a["balance"]) for a in overview["accounts"]] == [
        ("HDFC", "5000.00"),
        ("HDFC card", None),
    ]
    assert Decimal(overview["total_balance"]) == 5000
    card = overview["accounts"][1]
    assert (card["month_spending"], card["month_income"]) == ("300.00", "0")
    everyone = api.get("/api/overview").json()["accounts"]
    assert {a["name"] for a in everyone} == {"HDFC", "SBI", "ICICI", "HDFC card"}  # no mutual-fund folio


def test_overview_shows_and_totals_only_the_accounts_the_user_picked(
    api: TestClient, session: Session
) -> None:
    ids = make_world(session)
    today = datetime.now(IST).date()
    for key, amount, category in [
        ("hdfc", "1000", "Income"),
        ("sbi", "500", "Income"),
        ("card", "-300", "Groceries"),
    ]:
        cash(session, ids[key], amount, 1, key, category=ids[category]).occurred_on = today
    for key, balance in [("hdfc", 5000), ("sbi", 700)]:
        session.add(BalanceSnapshot(account_id=ids[key], as_of=datetime.now(UTC), balance=balance))
    session.commit()

    everything = api.get("/api/overview").json()
    assert (everything["customised"], everything["hidden_accounts"]) == (False, 0)
    assert Decimal(everything["total_balance"]) == 5700 and Decimal(everything["month_income"]) == 1500
    assert api.get("/api/overview/accounts").json() == {"account_ids": None}

    picked = [ids["hdfc"], ids["card"]]
    assert api.put("/api/overview/accounts", json={"account_ids": picked}).json() == {
        "account_ids": sorted(picked)
    }
    shown = api.get("/api/overview").json()
    assert {a["name"] for a in shown["accounts"]} == {"HDFC", "HDFC card"}
    assert (shown["customised"], shown["hidden_accounts"]) == (True, 2)
    assert [Decimal(shown[k]) for k in ("total_balance", "month_income", "month_spending")] == [
        5000,
        1000,
        300,
    ]
    assert shown["savings_rate_pct"] == "70.0"

    assert api.put("/api/overview/accounts", json={"account_ids": [ids["folio"]]}).status_code == 422
    assert api.put("/api/overview/accounts", json={"account_ids": []}).json() == {"account_ids": []}
    assert api.get("/api/overview").json()["accounts"] == []
    assert api.put("/api/overview/accounts", json={"account_ids": None}).json() == {"account_ids": None}
    assert len(api.get("/api/overview").json()["accounts"]) == 4


def test_health_reports_the_database(api: TestClient) -> None:
    assert api.get("/api/health").json() == {"status": "ok"}

    class Down:
        def execute(self, *_: object) -> None:
            raise OperationalError("SELECT 1", {}, Exception("down"))

    app.dependency_overrides[get_session] = lambda: Down()
    assert api.get("/api/health").status_code == 503


def test_failed_emails_can_be_listed_and_dismissed(api: TestClient, session: Session) -> None:
    box = GmailAccount(email="me@example.com", refresh_token_enc=b"x")
    session.add_all([box, EmailSource(name="bank_alerts", senders=["*@bank.example"], parser="bank_alert")])
    session.flush()
    session.add(
        ProcessedEmail(
            account_id=box.id,
            gmail_id="abc",
            source="bank_alerts",
            received_at=datetime(2026, 11, 1, tzinfo=UTC),
            status="failed",
            error_code="UnknownTemplateError",
        )
    )
    session.commit()

    [failed] = api.get("/api/gmail/emails").json()
    assert failed["gmail_url"] == "https://mail.google.com/mail/u/me%40example.com/#all/abc"
    assert "layout" in failed["reason"]
    assert api.post(f"/api/gmail/emails/{box.id}/abc/dismiss").status_code == 204
    assert api.get("/api/gmail/emails").json() == []


def test_ui_routes_fall_back_to_index_but_api_stays_json(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<div id=root></div>")
    (tmp_path / "assets" / "app-1a2b.js").write_text("console.log(1)")
    ui = FastAPI()

    @ui.get("/api/ping")
    def ping() -> dict[str, str]:
        return {"ok": "yes"}

    mount_ui(ui, tmp_path)
    client = TestClient(ui)

    page = client.get("/spending?month=2026-11")
    assert page.status_code == 200 and "root" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-cache"
    assert "immutable" in client.get("/assets/app-1a2b.js").headers["cache-control"]
    assert client.get("/api/ping").json() == {"ok": "yes"}
    missing = client.get("/api/nope")
    assert missing.status_code == 404 and missing.json() == {"detail": "Not Found"}


def test_ui_is_not_mounted_when_not_built(tmp_path: Path) -> None:
    ui = FastAPI()
    mount_ui(ui, tmp_path)
    assert TestClient(ui).get("/").status_code == 404


def test_nicknames_show_in_lists_and_survive_a_merge(api: TestClient, session: Session) -> None:
    ids = make_world(session)
    phantom = Account(kind="savings", name="HDFC ••card-2210", identifier="card-2210", details={})
    session.add(phantom)
    session.flush()
    phantom_id = phantom.id
    cash(session, ids["hdfc"], "-5", 1, "Shop")
    session.commit()

    saved = api.patch(f"/api/accounts/{ids['hdfc']}", json={"nickname": "  Salary  "})
    assert saved.json()["nickname"] == "Salary"
    api.patch(f"/api/accounts/{phantom_id}", json={"nickname": "Travel card"})
    [txn] = api.get("/api/transactions", params={"account_id": ids["hdfc"]}).json()
    assert txn["account"] == "Salary"
    # Fields that aren't sent stay as they are; a blank nickname clears it.
    api.patch(f"/api/accounts/{ids['hdfc']}", json={"owner_id": None})
    assert next(a for a in api.get("/api/accounts").json() if a["id"] == ids["hdfc"])["nickname"] == "Salary"

    api.post(f"/api/accounts/{phantom_id}/merge-into/{ids['hdfc']}")
    merged = next(a for a in api.get("/api/accounts").json() if a["id"] == ids["hdfc"])
    assert merged["nickname"] == "Salary"  # the card's nickname didn't become the account's
    assert merged["debit_cards"] == [{"suffix": "2210", "nickname": "Travel card"}]

    renamed = api.put(f"/api/accounts/{ids['hdfc']}/debit-cards/2210", json={"nickname": "Fuel"}).json()
    assert renamed["debit_cards"][0]["nickname"] == "Fuel"
    assert api.put(f"/api/accounts/{ids['hdfc']}/debit-cards/0000", json={"nickname": "x"}).status_code == 404
    api.patch(f"/api/accounts/{ids['hdfc']}", json={"nickname": " "})
    assert next(a for a in api.get("/api/accounts").json() if a["id"] == ids["hdfc"])["nickname"] is None


def test_search_finds_words_notes_and_amounts(api: TestClient, session: Session) -> None:
    ids = make_world(session)
    cash(session, ids["hdfc"], "-1500", 1, "Big Basket 100%")
    cash(session, ids["hdfc"], "-20", 2, "Tea stall").notes = "with Ravi"
    cash(session, ids["hdfc"], "-300", 3, "Bigger shop")
    session.commit()

    def found(q: str) -> list[str]:
        return [t["description"] for t in api.get("/api/transactions", params={"q": q}).json()]

    assert found("big basket") == ["Big Basket 100%"]  # every word, any case
    assert found("big") == ["Bigger shop", "Big Basket 100%"]
    assert found("100%") == ["Big Basket 100%"]  # % is not a wildcard
    assert found("ravi") == ["Tea stall"]  # notes are searched
    assert found("1,500") == ["Big Basket 100%"]  # amounts match either sign
    assert found("nothing") == []


def test_summary_totals_follow_the_filters_and_flag_transfers(api: TestClient, session: Session) -> None:
    ids = make_world(session)
    cash(session, ids["hdfc"], "1000", 1, "Salary", category=ids["Income"])
    cash(session, ids["hdfc"], "-300", 2, "Shop", category=ids["Groceries"])
    cash(session, ids["hdfc"], "-5000", 3, "to SBI", category=ids["Transfer"])
    cash(session, ids["sbi"], "-70", 4, "Shop")
    session.commit()

    everything = api.get("/api/transactions/summary").json()
    assert {k: Decimal(v) for k, v in everything.items() if k != "transactions"} == {
        "money_in": Decimal(1000),
        "money_out": Decimal(5370),
        "net": Decimal(-4370),
        "moved": Decimal(5000),
    }
    assert everything["transactions"] == 4
    shops = api.get("/api/transactions/summary", params={"q": "shop", "account_id": ids["hdfc"]}).json()
    assert shops["transactions"] == 1
    assert Decimal(shops["money_out"]) == Decimal(300) and Decimal(shops["moved"]) == 0
    empty = api.get("/api/transactions/summary", params={"since": "2030-01-01"}).json()
    assert (empty["transactions"], Decimal(empty["net"])) == (0, Decimal(0))


def test_notes_are_saved_trimmed_and_can_be_cleared(api: TestClient, session: Session) -> None:
    ids = make_world(session)
    txn_id = cash(session, ids["hdfc"], "-20", 1, "Tea").id
    session.commit()

    assert api.put(f"/api/transactions/{txn_id}/notes", json={"notes": "  lunch with Ravi "}).json() == {
        "notes": "lunch with Ravi"
    }
    assert api.get("/api/transactions").json()[0]["notes"] == "lunch with Ravi"
    assert api.put(f"/api/transactions/{txn_id}/notes", json={"notes": ""}).json() == {"notes": None}
    assert api.put(f"/api/transactions/{txn_id}/notes", json={"notes": "x" * 1001}).status_code == 422
    assert api.put("/api/transactions/9999/notes", json={"notes": "x"}).status_code == 404


def test_a_masked_upi_title_can_be_renamed_and_the_name_is_remembered(
    api: TestClient, session: Session
) -> None:
    ids = make_world(session)
    masked = "UPI to ******0000@ybl"
    first = cash(session, ids["hdfc"], "-120", 1, "")
    others = [cash(session, ids["hdfc"], "-80", 2, ""), cash(session, ids["hdfc"], "-5", 3, "")]
    for t in (first, *others):
        t.description = masked
    others[1].description = "  upi TO ******0000@ybl "  # the same place, written differently
    unrelated = cash(session, ids["hdfc"], "-9", 4, "")
    unrelated.description = "UPI to ******9999@ybl"
    session.commit()

    done = api.put(f"/api/transactions/{first.id}/merchant", json={"name": "  Ravi   Tea Stall "})
    assert done.json() == {"name": "Ravi Tea Stall", "transactions": 3}
    titles = {t["id"]: t["merchant"] for t in api.get("/api/transactions").json()}
    assert titles == {
        first.id: "Ravi Tea Stall",
        others[0].id: "Ravi Tea Stall",
        others[1].id: "Ravi Tea Stall",
        unrelated.id: None,
    }
    found = api.get("/api/transactions", params={"q": "ravi tea"}).json()  # the new name is searchable
    assert len(found) == 3
    assert {t["id"]: t["description"] for t in found}[first.id] == masked  # the original is kept

    # A later transaction with the same description is named when merchants are linked again.
    later = cash(session, ids["hdfc"], "-60", 5, "")
    later.description = masked
    session.commit()
    api.post("/api/categories/refresh")
    assert {t["id"]: t["merchant"] for t in api.get("/api/transactions").json()}[later.id] == "Ravi Tea Stall"

    # Renaming again changes the one merchant everywhere; blank or unknown is refused.
    assert (
        api.put(f"/api/transactions/{later.id}/merchant", json={"name": "Ravi's chai"}).json()["transactions"]
        == 4
    )
    assert api.put(f"/api/transactions/{first.id}/merchant", json={"name": "   "}).status_code == 422
    assert api.put(f"/api/transactions/{first.id}/merchant", json={"name": "x" * 201}).status_code == 422
    assert api.put("/api/transactions/9999/merchant", json={"name": "x"}).status_code == 404


@pytest.mark.parametrize(
    ("statement_day", "today", "expected"),
    [
        (15, date(2026, 12, 3), (date(2026, 11, 16), date(2026, 12, 15))),
        (15, date(2026, 12, 15), (date(2026, 11, 16), date(2026, 12, 15))),
        (15, date(2026, 12, 16), (date(2026, 12, 16), date(2027, 1, 15))),
        (31, date(2027, 2, 10), (date(2027, 2, 1), date(2027, 2, 28))),  # short month ends on its last day
        (31, date(2027, 3, 1), (date(2027, 3, 1), date(2027, 3, 31))),
        (5, date(2026, 12, 31), (date(2026, 12, 6), date(2027, 1, 5))),
    ],
)
def test_billing_cycle_bounds(statement_day: int, today: date, expected: tuple[date, date]) -> None:
    assert cycle_bounds(statement_day, today) == expected


def test_card_cycles_total_each_cycle_and_need_a_statement_day(
    api: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = make_world(session)
    card = ids["card"]
    for day, amount in [(10, "-100"), (16, "-200"), (20, "-50"), (21, "30")]:
        cash(session, card, amount, day, "Shop")
    cash(session, ids["hdfc"], "-999", 17, "Other account")
    session.commit()

    assert api.get(f"/api/cards/{card}/cycles").status_code == 422
    [listed] = api.get("/api/cards").json()
    assert (listed["statement_day"], listed["cycle"]) == (None, None)
    assert api.patch(f"/api/accounts/{ids['hdfc']}", json={"statement_day": 5}).status_code == 422
    assert api.patch(f"/api/accounts/{card}", json={"statement_day": 32}).status_code == 422
    assert api.patch(f"/api/accounts/{card}", json={"statement_day": 15}).json()["statement_day"] == 15

    assert api.get(f"/api/cards/{card}/cycles", params={"count": 400}).status_code == 422
    monkeypatch.setattr("app.api.cards.today_ist", lambda: date(2026, 11, 25))
    found = api.get(f"/api/cards/{card}/cycles", params={"count": 2}).json()
    [current] = api.get("/api/cards").json()
    assert [(c["start"], c["end"], c["current"]) for c in found] == [
        ("2026-11-16", "2026-12-15", True),
        ("2026-10-16", "2026-11-15", False),
    ]
    assert [found[0][k] for k in ("spent", "credits", "outstanding")] == ["250.00", "30.00", "220.00"]
    assert (found[0]["transactions"], found[1]["spent"]) == (3, "100.00")
    assert current["cycle"] == found[0]


def test_tag_names_are_cleaned_and_unique_whatever_the_case(api: TestClient) -> None:
    made = api.post("/api/tags", json={"name": "  #Trip Munnar "})
    assert (made.status_code, made.json()["name"]) == (201, "Trip-Munnar")
    trip = made.json()["id"]
    online = api.post("/api/tags", json={"name": "online"}).json()["id"]

    assert api.post("/api/tags", json={"name": "#trip-munnar"}).status_code == 409
    assert api.post("/api/tags", json={"name": " # "}).status_code == 422
    assert api.post("/api/tags", json={"name": "x" * 51}).status_code == 422
    assert api.patch(f"/api/tags/{online}", json={"name": "TRIP-MUNNAR"}).status_code == 409
    assert api.patch(f"/api/tags/{online}", json={"name": "Online"}).json()["name"] == "Online"  # its own
    assert api.patch("/api/tags/9999", json={"name": "x"}).status_code == 404
    assert [t["name"] for t in api.get("/api/tags").json()] == ["Online", "Trip-Munnar"]
    assert api.delete(f"/api/tags/{trip}").status_code == 204
    assert api.delete(f"/api/tags/{trip}").status_code == 404


def test_a_renamed_tag_shows_on_its_transactions_and_a_deleted_one_leaves_them(
    api: TestClient, session: Session
) -> None:
    ids = make_world(session)
    me = Person(name="Me", relation="self")
    session.add(me)
    session.flush()
    session.get_one(Account, ids["hdfc"]).owner_id = me.id
    cab = cash(session, ids["hdfc"], "-400", 1, "Cab").id
    hotel = cash(session, ids["sbi"], "-9000", 2, "Hotel").id
    gone = cash(session, ids["sbi"], "-10", 3, "Deleted later").id
    session.commit()
    trip, online = (api.post("/api/tags", json={"name": n}).json()["id"] for n in ("trip", "online"))

    def tags_of(description: str) -> list[str]:
        rows = api.get("/api/transactions").json()
        return [t["name"] for t in next(r for r in rows if r["description"] == description)["tags"]]

    def counts(**params: int) -> dict[str, int]:
        return {t["name"]: t["transactions"] for t in api.get("/api/tags", params=params).json()}

    chosen = api.put(f"/api/transactions/{cab}/tags", json={"tag_ids": [trip, online]}).json()
    assert [t["name"] for t in chosen] == ["online", "trip"]  # by name
    api.put(f"/api/transactions/{hotel}/tags", json={"tag_ids": [trip]})
    api.put(f"/api/transactions/{gone}/tags", json={"tag_ids": [trip]})
    api.delete(f"/api/transactions/{gone}")
    assert counts() == {"online": 1, "trip": 2}  # the deleted transaction is not counted
    assert counts(owner_id=me.id) == {"online": 1, "trip": 1}

    api.patch(f"/api/tags/{trip}", json={"name": "munnar-2026"})
    assert (tags_of("Cab"), tags_of("Hotel")) == (["munnar-2026", "online"], ["munnar-2026"])
    api.put(f"/api/transactions/{cab}/tags", json={"tag_ids": [trip]})  # replaces: online is off
    assert tags_of("Cab") == ["munnar-2026"]

    api.delete(f"/api/tags/{trip}")
    assert (tags_of("Cab"), tags_of("Hotel")) == ([], [])
    assert len(api.get("/api/transactions").json()) == 2  # the transactions stay
    assert api.put(f"/api/transactions/{cab}/tags", json={"tag_ids": [trip]}).status_code == 422  # unknown
    assert api.put(f"/api/transactions/{cab}/tags", json={"tag_ids": [online] * 11}).status_code == 422
    assert api.put("/api/transactions/9999/tags", json={"tag_ids": []}).status_code == 404


def test_transactions_are_filtered_searched_and_totalled_by_tag(api: TestClient, session: Session) -> None:
    ids = make_world(session)
    cab = cash(session, ids["hdfc"], "-400", 1, "Cab").id
    hotel = cash(session, ids["hdfc"], "-9000", 2, "Hotel").id
    cash(session, ids["hdfc"], "-20", 3, "Tea")
    session.commit()
    trip, online = (api.post("/api/tags", json={"name": n}).json()["id"] for n in ("trip-munnar", "online"))
    api.put(f"/api/transactions/{cab}/tags", json={"tag_ids": [trip, online]})
    api.put(f"/api/transactions/{hotel}/tags", json={"tag_ids": [trip]})

    def found(**params: str | int) -> list[str]:
        return [t["description"] for t in api.get("/api/transactions", params=params).json()]

    assert found(tag_id=trip) == ["Hotel", "Cab"]
    assert found(tag_id=online) == ["Cab"]
    assert found(untagged=True) == ["Tea"]
    assert found(q="munnar") == found(q="#MUNNAR") == ["Hotel", "Cab"]  # tag names are searched
    assert found(q="#munnar hotel") == ["Hotel"]
    totals = api.get("/api/transactions/summary", params={"tag_id": trip}).json()
    assert (totals["transactions"], Decimal(totals["money_out"])) == (2, Decimal(9400))


def test_transactions_carry_their_time_and_a_day_is_ordered_by_it(api: TestClient, session: Session) -> None:
    ids = make_world(session)
    for name, hour in [("Morning", 9), ("No time", None), ("Evening", 19)]:
        t = cash(session, ids["hdfc"], "-10", 5, name)
        t.occurred_at = datetime(2026, 11, 5, hour, 30, tzinfo=IST) if hour is not None else None
    cash(session, ids["hdfc"], "-10", 6, "Next day")
    session.commit()

    rows = api.get("/api/transactions").json()

    assert [t["description"] for t in rows] == ["Next day", "Evening", "Morning", "No time"]
    assert rows[3]["occurred_at"] is None
    assert datetime.fromisoformat(rows[1]["occurred_at"]) == datetime(2026, 11, 5, 19, 30, tzinfo=IST)


def test_export_holds_every_matching_transaction_under_its_filters_and_totals(
    api: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = make_world(session)
    session.get_one(Account, ids["hdfc"]).nickname = "Salary \u2022\u20222201"
    formula = cash(session, ids["hdfc"], "-150000.50", 2, "=HYPERLINK(1)", category=ids["Groceries"])
    formula.occurred_at = datetime(2026, 11, 2, 9, 5, tzinfo=IST)
    formula.notes = "for \u0b85\u0bae\u0bcd\u0bae\u0bbe"
    cash(session, ids["hdfc"], "1000", 3, "Salary", category=ids["Income"])
    cash(session, ids["sbi"], "-70", 4, "Other account")
    cash(session, ids["hdfc"], "-5", 1, "Before the period")
    session.commit()
    trip = api.post("/api/tags", json={"name": "trip"}).json()["id"]
    api.put(f"/api/transactions/{formula.id}/tags", json={"tag_ids": [trip]})
    filters: dict[str, str | int] = {"account_id": ids["hdfc"], "since": "2026-11-02", "until": "2026-11-30"}

    xlsx = api.get("/api/transactions/export", params={"format": "xlsx", **filters})
    assert xlsx.status_code == 200
    assert xlsx.headers["content-disposition"] == (
        'attachment; filename="arthascope-transactions-2026-11-02-to-2026-11-30.xlsx"'
    )
    sheet = load_workbook(io.BytesIO(xlsx.content)).worksheets[0]
    cells = list(sheet.iter_rows())
    values = [[c.value for c in row] for row in cells]
    assert values[1][:2] == ["Period", "2 Nov 2026 to 30 Nov 2026"]
    assert values[2][:2] == ["Account", "Salary \u2022\u20222201"]
    assert [row[:2] for row in values[3:7]] == [
        ["Transactions", 2],
        ["Money in", 1000],
        ["Money out", 150000.5],
        ["Net", -149000.5],
    ]
    assert tuple(values[8]) == export.COLUMNS
    assert values[9:] == [  # newest first; only the account and the period asked for
        [datetime(2026, 11, 3), None, "Salary \u2022\u20222201", "Salary", "Income", None, None, None, 1000],
        [
            datetime(2026, 11, 2),
            "09:05",
            "Salary \u2022\u20222201",
            "=HYPERLINK(1)",
            "Groceries",
            "#trip",
            None,
            "for \u0b85\u0bae\u0bcd\u0bae\u0bbe",
            -150000.5,
        ],
    ]
    assert cells[10][3].data_type == "s"  # text from an email is never a formula

    pdf = api.get("/api/transactions/export", params={"format": "pdf", **filters})
    assert pdf.headers["content-type"] == "application/pdf"
    with pdfplumber.open(io.BytesIO(pdf.content)) as doc:
        text = "\n".join(page.extract_text() for page in doc.pages)
    for expected in (
        "Period: 2 Nov 2026 to 30 Nov 2026",
        "Transactions: 2 Money in: 1,000.00 Money out: 1,50,000.50 Net: -1,49,000.50",
        "Salary **2201",  # the built-in font has no bullet
        "=HYPERLINK(1)",
        "#trip",
        "-1,50,000.50",
        "Page 1 of 1",
    ):
        assert expected in text
    assert "Other account" not in text and "Before the period" not in text

    everything = api.get("/api/transactions/export", params={"format": "pdf"})
    assert "arthascope-transactions-all.pdf" in everything.headers["content-disposition"]
    monkeypatch.setitem(export.MAX_ROWS, export.Format.PDF, 3)
    refused = api.get("/api/transactions/export", params={"format": "pdf"})
    assert refused.status_code == 422 and "4 transactions match" in refused.json()["detail"]
    assert api.get("/api/transactions/export", params={"format": "csv"}).status_code == 422
