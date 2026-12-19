"""Groww import and reconciliation (synthetic workbooks; no personal data)."""

import io
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from app.analytics import networth
from app.db.models import (
    Account,
    HoldingSnapshot,
    Institution,
    Instrument,
    InvestmentTransaction,
    Person,
    Price,
)
from app.db.session import get_session
from app.domain import broker_import
from app.domain.groww.files import GrowwFile
from app.main import app
from app.parsers.groww import UnsupportedFileError, import_groww, read

GOLD = "INF204KB17I5"
TODAY = date(2026, 12, 1)


def workbook(rows: list[list[Any]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    for row in rows:
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def stock_orders(orders: list[list[Any]], holder: str = "T M Test") -> bytes:
    head = ["Stock name", "Symbol", "ISIN", "Type", "Quantity", "Value", "Exchange"]
    head += ["Exchange Order Id", "Execution date and time", "Order status"]
    return workbook([["Name", holder], [], head, *orders])


def stock_order(kind: str, qty: int, value: int, when: str, ref: str, isin: str = GOLD) -> list[Any]:
    return ["NIP IND ETF GOLD BEES", "GOLDBEES", isin, kind, qty, value, "NSE", ref, when, "Executed"]


def stock_holdings(rows: list[list[Any]], on: str = "30-11-2026") -> bytes:
    head = ["Stock Name", "ISIN", "Quantity", "Average buy price", "Buy value", "Closing price"]
    head += ["Closing value", "Unrealised P&L"]
    return workbook(
        [["Name", "T M Test"], [], [f"Holdings statement for stocks as on {on}"], [], head, *rows]
    )


def fund_holdings(rows: list[list[Any]]) -> bytes:
    head = ["Scheme Name", "AMC", "Category", "Sub-category", "Folio No.", "Source", "Units"]
    head += ["Invested Value", "Current Value", "Returns", "XIRR"]
    return workbook([["Name", "T M Test"], ["HOLDINGS AS ON 2026-12-01"], [], head, *rows])


def fund_orders(rows: list[list[Any]]) -> bytes:
    head = ["Scheme Name", "Transaction Type", "Units", "NAV", "Amount", "Date"]
    return workbook([["Personal Details"], ["Name", "T M Test"], [], head, *rows])


@pytest.fixture
def groww(session: Session) -> Account:
    broker = Institution(name="GROWW INVEST TECH PRIVATE LIMITED", kind="broker")
    owner = Person(name="T M Test", relation="spouse", is_primary=False)
    session.add_all([broker, owner])
    session.flush()
    demat = Account(
        kind="demat", name="Groww", identifier="IN1", details={}, owner_id=owner.id, institution_id=broker.id
    )
    session.add(demat)
    session.flush()
    return demat


def instrument(session: Session, name: str, isin: str, kind: str = "etf") -> Instrument:
    inst = Instrument(kind=kind, name=name, isin=isin, asset_class="gold", terms={})
    session.add(inst)
    session.flush()
    return inst


def snapshot(session: Session, account: Account, inst: Instrument, units: int, on: date) -> None:
    session.add(
        HoldingSnapshot(
            account_id=account.id,
            instrument_id=inst.id,
            as_of=on,
            units=Decimal(units),
            price=Decimal(100),
            value=Decimal(units * 100),
        )
    )
    session.add(Price(instrument_id=inst.id, price_date=date(2026, 11, 30), price=Decimal(100)))
    session.flush()


def units_now(session: Session) -> dict[str, Decimal]:
    names: dict[int | None, str] = {i: n for i, n in session.execute(select(Instrument.id, Instrument.name))}
    return {str(names[p.instrument_id]): p.units or Decimal(0) for p in networth.positions(session, TODAY)}


def test_stock_orders_after_the_latest_statement_update_units_and_reimport_is_a_noop(
    session: Session, groww: Account
) -> None:
    gold = instrument(session, "Gold BeES", GOLD)
    snapshot(session, groww, gold, 1642, date(2026, 10, 31))
    data = stock_orders(
        [
            stock_order("BUY", 10, 1000, "08-06-2026 11:21 AM", "1"),  # already in the 31 Oct units
            stock_order("SELL", 800, 81120, "20-11-2026 12:28 PM", "2"),
            ["X", "X", GOLD, "BUY", 5, 500, "NSE", "3", "21-11-2026 09:00 AM", "Rejected"],
        ]
    )

    first = import_groww(session, data)
    assert first.counts == {"added": 1, "history": 1}
    assert [(i.name, i.units_file) for i in first.items] == [("NIP IND ETF GOLD BEES", Decimal(-800))]
    assert import_groww(session, data).counts == {"matched": 2}

    sell = session.scalars(select(InvestmentTransaction).where(InvestmentTransaction.kind == "sell")).one()
    assert (sell.units, sell.amount, sell.price) == (Decimal(-800), Decimal(81120), Decimal("101.400000"))
    assert (sell.dedupe_key or "").startswith(f"groww|{GOLD}|sell|800|")  # stable: earlier imports use it
    assert units_now(session) == {"Gold BeES": Decimal(842)}


def test_stock_holdings_statement_corrects_adds_and_closes(session: Session, groww: Account) -> None:
    gold = instrument(session, "Gold BeES", GOLD)
    sold = instrument(session, "Sold Co", "INE000000001", kind="stock")
    snapshot(session, groww, gold, 1642, date(2026, 10, 31))
    snapshot(session, groww, sold, 5, date(2026, 10, 31))

    report = import_groww(
        session,
        stock_holdings(
            [
                ["NIP IND ETF GOLD BEES", GOLD, 842, 90, 75780, 100, 84200, 8420],
                ["NEW CO", "INE000000002", 3, 10, 30, 12, 36, 6],
                ["REDEEMED NCD", "INE000000003", 1, 0, 0, 0, 0, 0],
            ]
        ),
    )

    assert report.as_of == date(2026, 11, 30)
    assert report.counts == {"updated": 1, "added": 1, "matched": 1, "closed": 1}
    by_status = {i.status: i for i in report.items}
    assert (by_status["updated"].units_app, by_status["updated"].units_file) == (Decimal(1642), Decimal(842))
    assert by_status["closed"].name == "Sold Co"
    assert units_now(session) == {"Gold BeES": Decimal(842), "NEW CO": Decimal(3)}


def folio_with_funds(session: Session, groww: Account) -> tuple[Account, Instrument, Instrument]:
    folio = Account(
        kind="mf_folio", name="Folio", identifier="40123456/78", details={}, owner_id=groww.owner_id
    )
    gold = instrument(session, "HDFC Gold ETF Fund of Fund", "INF179K01VX0", kind="mutual_fund")
    small = instrument(session, "HDFC Small Cap Fund", "INF179KA1RW5", kind="mutual_fund")
    session.add(folio)
    session.flush()
    snapshot(session, folio, gold, 757, date(2026, 11, 27))
    snapshot(session, folio, small, 118, date(2026, 11, 27))
    return folio, gold, small


def test_fund_holdings_match_by_folio_and_name_and_report_what_cannot_be_placed(
    session: Session, groww: Account
) -> None:
    folio_with_funds(session, groww)
    other = Account(kind="mf_folio", name="O", identifier="555/1", details={}, owner_id=groww.owner_id)
    session.add(other)
    session.flush()
    instrument(session, "Quant Large & Mid Cap Fund", "INF966L01648", kind="mutual_fund")

    report = import_groww(
        session,
        fund_holdings(
            [
                [
                    "HDFC Gold ETF Fund of Fund Direct Plan Growth",
                    "HDFC",
                    "Gold",
                    "Gold",
                    "40123456",
                    "Groww",
                    700,
                    1,
                    28000,
                ],
                ["Unknown Fund Direct Growth", "X", "Equity", "Large", "999999", "Groww", 5, 1, 5],
                ["Quant Large and Mid Cap Fund Direct Growth", "Q", "Equity", "Mid", "555", "Groww", 9, 1, 9],
            ]
        ),
    )

    statuses = {i.name: (i.status, i.note) for i in report.items}
    assert statuses["HDFC Gold ETF Fund of Fund Direct Plan Growth"][0] == "updated"
    assert statuses["Unknown Fund Direct Growth"][0] == "unresolved"
    assert statuses["Quant Large and Mid Cap Fund Direct Growth"][0] == "unresolved"  # not held in that folio
    assert statuses["HDFC Small Cap Fund"][0] == "closed"  # same folio, not in the statement
    assert units_now(session) == {"HDFC Gold ETF Fund of Fund": Decimal(700)}


def test_a_fund_only_traded_in_a_deleted_transaction_is_not_held(session: Session, groww: Account) -> None:
    folio = Account(kind="mf_folio", name="F", identifier="777/1", details={}, owner_id=groww.owner_id)
    fund = instrument(session, "HDFC Small Cap Fund", "INF179KA1RW5", kind="mutual_fund")
    session.add(folio)
    session.flush()
    session.add(
        InvestmentTransaction(
            account_id=folio.id,
            instrument_id=fund.id,
            trade_date=date(2026, 11, 2),
            kind="buy",
            units=Decimal(5),
            amount=Decimal(-500),
            deleted_at=datetime(2026, 11, 3, tzinfo=UTC),
        )
    )
    session.flush()

    row = ["HDFC Small Cap Fund Direct Growth", "HDFC", "Equity", "Small", "777", "Groww", 5, 1, 5]
    report = import_groww(session, fund_holdings([row]))

    assert [i.status for i in report.items] == ["unresolved"]
    assert units_now(session) == {}


def test_fund_orders_match_with_date_slack_add_newer_and_skip_older(session: Session, groww: Account) -> None:
    folio, gold, _ = folio_with_funds(session, groww)
    session.add(
        InvestmentTransaction(
            account_id=folio.id,
            instrument_id=gold.id,
            trade_date=date(2026, 11, 12),  # a CAS has the NAV date, Groww the order date
            kind="buy",
            units=Decimal("45.98"),
            amount=Decimal(-1999),
        )
    )
    session.flush()
    name = "HDFC Gold ETF Fund of Fund Direct Plan Growth"

    report = import_groww(
        session,
        fund_orders(
            [
                [name, "PURCHASE", "45.98", "43.49", "1,999", "11 Nov 2026"],
                [name, "PURCHASE", "40", "50", "2,000", "28 Nov 2026"],
                [name, "REDEEM", "10", "40", "400", "01 Nov 2026"],
                ["Mystery Fund Direct Growth", "PURCHASE", "1", "1", "1", "28 Nov 2026"],
            ]
        ),
    )

    assert report.counts == {"matched": 1, "added": 1, "not_in_app": 1, "unresolved": 1}
    added = session.scalars(select(InvestmentTransaction).where(InvestmentTransaction.source == "file")).one()
    assert (added.trade_date, added.units, added.amount) == (date(2026, 11, 28), Decimal(40), Decimal(-2000))
    assert units_now(session)["HDFC Gold ETF Fund of Fund"] == Decimal(797)  # 757 + 40


def test_unsupported_files_and_unknown_holders_are_rejected(session: Session, groww: Account) -> None:
    with pytest.raises(broker_import.BrokerImportError):
        import_groww(session, b"not an xlsx")
    with pytest.raises(broker_import.BrokerImportError):
        import_groww(session, workbook([["Name", "T M Test"], ["nothing", "useful"]]))
    with pytest.raises(broker_import.BrokerImportError):
        import_groww(session, stock_orders([], holder="Someone Else"))
    # The chosen type must match the file; nothing is imported otherwise.
    with pytest.raises(broker_import.BrokerImportError, match="not a mutual fund holdings"):
        import_groww(session, stock_orders([]), expect="mf_holdings")


def test_a_workbook_that_unpacks_to_too_much_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.parsers.groww._MAX_UNPACKED_BYTES", 100)
    with pytest.raises(UnsupportedFileError, match="too large once unpacked"):
        read(stock_orders([]))


def test_holdings_without_a_statement_date_are_rejected(session: Session, groww: Account) -> None:
    undated = workbook([["Name", "T M Test"], [], ["Stock Name", "ISIN", "Quantity"]])
    with pytest.raises(broker_import.BrokerImportError, match="statement date"):
        import_groww(session, undated)
    # The domain refuses a holdings file whose reader found no date, rather than assuming one.
    no_date = GrowwFile("stocks_holdings", "T M Test", None, [], [], [], [])
    with pytest.raises(broker_import.BrokerImportError, match="'as on' date"):
        broker_import.import_file(session, no_date)


def test_file_kind_is_detected_from_the_header() -> None:
    assert read(stock_orders([])).kind == "stocks_orders"
    assert read(stock_holdings([])).kind == "stocks_holdings"
    assert read(fund_holdings([])).kind == "mf_holdings"
    assert read(fund_orders([])).kind == "mf_orders"


def test_a_stock_file_looks_its_instruments_up_once(session: Session, groww: Account) -> None:
    instrument(session, "Known Co", "INE000000100", kind="stock")
    lines = [["Known Co", "INE000000100", 1, 1, 1, 1, 1, 0]]
    lines += [[f"New Co {n}", f"INE00000{n:04d}", 1, 1, 1, 1, 1, 0] for n in range(1, 21)]
    selects: list[str] = []

    def count(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        if statement.startswith("SELECT") and "FROM instrument " in statement:
            selects.append(statement)

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        report = import_groww(session, stock_holdings(lines))
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert report.counts == {"added": 21}
    assert len(selects) <= 3  # the ISIN lookup and the closing check, not one query per line


def test_the_groww_endpoint_returns_the_report(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as s:
        broker = Institution(name="GROWW INVEST TECH PRIVATE LIMITED", kind="broker")
        owner = Person(name="T M Test", relation="spouse", is_primary=False)
        s.add_all([broker, owner])
        s.flush()
        s.add(
            Account(
                kind="demat",
                name="Groww",
                identifier="IN1",
                details={},
                owner_id=owner.id,
                institution_id=broker.id,
            )
        )
        s.commit()

    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            holdings = stock_holdings([["NEW CO", "INE000000002", 3, 10, 30, 12, 36, 6]])
            ok = client.post("/api/imports/broker/groww", files={"file": ("h.xlsx", holdings)})
            assert ok.status_code == 200
            assert ok.json()["counts"] == {"added": 1}
            assert ok.json()["items"][0]["name"] == "NEW CO"
            wrong = client.post(
                "/api/imports/broker/groww",
                params={"expect": "mf_orders"},
                files={"file": ("h.xlsx", stock_orders([]))},
            )
            assert wrong.status_code == 422
    finally:
        app.dependency_overrides.clear()
