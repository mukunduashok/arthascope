import csv
import io
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.analytics import networth
from app.api import networth as networth_api
from app.db import locks
from app.db.models import (
    Account,
    BalanceSnapshot,
    HoldingSnapshot,
    Instrument,
    InvestmentTransaction,
    Price,
    Valuation,
)
from app.db.session import get_session
from app.main import app
from app.market import prices

DAY = date(2026, 11, 30)


def test_parse_amfi_maps_both_isins_and_skips_headers_and_na() -> None:
    text = (
        "Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date\r\n"
        "Open Ended Schemes(Equity Scheme - Flexi Cap Fund)\r\n\r\n"
        "118955;INF179K01VX0;-;HDFC Flexi Cap Fund - Growth Option - Direct Plan;2050.123;28-Nov-2026\r\n"
        "100001;INF000A01001;INF000A01002;Some IDCW Fund;12.5;28-Nov-2026\r\n"
        "100002;INF000A01003;-;Wound up fund;N.A.;28-Nov-2026\r\n"
    )
    quotes, names = prices.parse_amfi(text)
    assert names["INF179K01VX0"] == "HDFC Flexi Cap Fund - Growth Option - Direct Plan"
    assert quotes == {
        "INF179K01VX0": (date(2026, 11, 28), Decimal("2050.123")),
        "INF000A01001": (date(2026, 11, 28), Decimal("12.5")),
        "INF000A01002": (date(2026, 11, 28), Decimal("12.5")),
    }


def test_parse_nse_prefers_the_eq_series() -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, ["TradDt", "ISIN", "TckrSymb", "SctySrs", "ClsPric"])
    w.writeheader()
    w.writerow(
        {
            "TradDt": "2026-11-27",
            "ISIN": "INE009A01021",
            "TckrSymb": "INFY",
            "SctySrs": "BE",
            "ClsPric": "1.00",
        }
    )
    w.writerow(
        {
            "TradDt": "2026-11-27",
            "ISIN": "INE009A01021",
            "TckrSymb": "INFY",
            "SctySrs": "EQ",
            "ClsPric": "1151.30",
        }
    )
    zipped = io.BytesIO()
    with zipfile.ZipFile(zipped, "w") as z:
        z.writestr("bhav.csv", buf.getvalue())
    assert prices.parse_nse(zipped.getvalue()) == {"INE009A01021": (date(2026, 11, 27), Decimal("1151.30"))}


def setup_portfolio(s: Session) -> dict[str, int]:
    folio = Account(kind="mf_folio", name="Folio", identifier="F1", details={})
    demat = Account(kind="demat", name="Wint demat", identifier="IN1", details={})
    bank = Account(kind="savings", name="HDFC", identifier="4321", details={})
    card = Account(kind="credit_card", name="Card", identifier="7788", details={})
    fund = Instrument(kind="mutual_fund", name="Flexi", isin="INF000000001", asset_class="equity", terms={})
    bond = Instrument(
        kind="bond",
        name="NCD",
        isin="INE000000001",
        asset_class="debt",
        maturity_date=date(2027, 5, 21),
        terms={},
    )
    matured = Instrument(kind="bond", name="Matured", isin="INE000000002", asset_class="debt", terms={})
    new_bond = Instrument(kind="bond", name="New", isin="INE000000003", asset_class="debt", terms={})
    past_maturity = Instrument(
        kind="bond",
        name="Redeemed",
        isin="INE000000004",
        asset_class="debt",
        maturity_date=date(2026, 11, 20),
        terms={},
    )
    unlisted = Instrument(kind="stock", name="Unlisted", isin="INE000000005", asset_class="equity", terms={})
    s.add_all([folio, demat, bank, card, fund, bond, matured, new_bond, past_maturity, unlisted])
    s.flush()
    s.add_all(
        [
            # Still listed by the last statement, but past its maturity date: not valued.
            HoldingSnapshot(
                account_id=demat.id,
                instrument_id=past_maturity.id,
                as_of=date(2026, 10, 31),
                units=Decimal(1),
                price=Decimal(10000),
                value=Decimal(10000),
            ),
            HoldingSnapshot(
                account_id=folio.id,
                instrument_id=fund.id,
                as_of=date(2026, 11, 27),
                units=Decimal(10),
                price=Decimal(100),
                value=Decimal(1000),
            ),
            # SIP after the statement adds units; valued at the latest NAV.
            InvestmentTransaction(
                account_id=folio.id,
                instrument_id=fund.id,
                trade_date=date(2026, 11, 28),
                kind="sip",
                units=Decimal(2),
                price=Decimal(110),
                amount=Decimal(-220),
            ),
            Price(instrument_id=fund.id, price_date=date(2026, 11, 29), price=Decimal(120)),
            Price(instrument_id=fund.id, price_date=date(2026, 12, 1), price=Decimal(999)),  # future: ignored
            # Bond at book value minus principal repaid since the statement.
            HoldingSnapshot(
                account_id=demat.id,
                instrument_id=bond.id,
                as_of=date(2026, 10, 31),
                units=Decimal(2),
                price=Decimal(10000),
                value=Decimal(20000),
            ),
            InvestmentTransaction(
                account_id=demat.id,
                instrument_id=bond.id,
                trade_date=date(2026, 11, 5),
                kind="principal_repayment",
                amount=Decimal(800),
            ),
            # Matured after the statement: gone.
            HoldingSnapshot(
                account_id=demat.id,
                instrument_id=matured.id,
                as_of=date(2026, 10, 31),
                units=Decimal(1),
                value=Decimal(10000),
            ),
            InvestmentTransaction(
                account_id=demat.id,
                instrument_id=matured.id,
                trade_date=date(2026, 11, 11),
                kind="maturity",
                amount=Decimal(10000),
            ),
            # Bought before the latest statement but listed by none: no longer held.
            InvestmentTransaction(
                account_id=demat.id,
                instrument_id=unlisted.id,
                trade_date=date(2026, 9, 5),
                kind="buy",
                units=Decimal(1),
                price=Decimal(1124),
                amount=Decimal(-1124),
            ),
            # Bought after the statement: units x purchase price.
            InvestmentTransaction(
                account_id=demat.id,
                instrument_id=new_bond.id,
                trade_date=date(2026, 11, 13),
                kind="buy",
                units=Decimal(2),
                price=Decimal("10049.93"),
                amount=Decimal("-20106.44"),
            ),
            BalanceSnapshot(
                account_id=bank.id, as_of=datetime(2026, 11, 29, 10, tzinfo=UTC), balance=Decimal(5000)
            ),
            BalanceSnapshot(
                account_id=bank.id, as_of=datetime(2026, 11, 30, 10, tzinfo=UTC), balance=Decimal(4500)
            ),
            BalanceSnapshot(
                account_id=card.id, as_of=datetime(2026, 11, 30, 10, tzinfo=UTC), balance=Decimal(-3000)
            ),
        ]
    )
    s.flush()
    return {"folio": folio.id, "demat": demat.id, "bank": bank.id}


def test_positions_apply_each_valuation_rule(session: Session) -> None:
    ids = setup_portfolio(session)

    got = {(p.account_id, p.asset_class, p.value) for p in networth.positions(session, DAY)}

    assert got == {
        (ids["folio"], "equity", Decimal("1440.00")),  # (10 + 2) x 120
        (ids["demat"], "debt", Decimal(19200)),  # 20000 - 800 repaid
        (ids["demat"], "debt", Decimal("20099.86")),  # 2 x 10049.93
        (ids["bank"], "cash", Decimal(4500)),  # latest balance; card is not an asset here
    }


def test_positions_for_many_days_match_one_day_at_a_time_and_can_be_limited_to_accounts(
    session: Session,
) -> None:
    ids = setup_portfolio(session)
    days = [date(2026, 11, 1), date(2026, 11, 12), date(2026, 11, 28), DAY]

    many = networth.positions_for(session, days)

    def key(p: networth.Position) -> tuple[int, int | None, Decimal]:
        return p.account_id, p.instrument_id, p.value

    for day in days:
        assert sorted(map(key, many[day]), key=str) == sorted(
            map(key, networth.positions(session, day)), key=str
        )
    assert any(p.value for p in many[days[0]])
    only_bank = networth.positions(session, DAY, account_ids={ids["bank"]})
    assert [(p.account_id, p.value) for p in only_bank] == [(ids["bank"], Decimal(4500))]


def test_save_valuation_replaces_the_day(session: Session) -> None:
    setup_portfolio(session)
    assert networth.save_valuation(session, DAY) == 4
    assert networth.save_valuation(session, DAY) == 4
    assert session.query(Valuation).count() == 4


def test_networth_api(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as s:
        setup_portfolio(s)
        s.commit()
        networth.save_valuation(s, DAY)
        s.commit()

    def override():  # type: ignore[no-untyped-def]
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            body = client.get("/api/networth", params={"as_of": DAY.isoformat()}).json()
            hist = client.get("/api/networth/history").json()
    finally:
        app.dependency_overrides.clear()

    assert Decimal(body["total"]) == Decimal("45239.86")
    assert {k: Decimal(v) for k, v in body["by_asset_class"].items()} == {
        "equity": Decimal("1440.00"),
        "debt": Decimal("39299.86"),
        "cash": Decimal(4500),
    }
    assert {k: Decimal(v) for k, v in body["by_type"].items()} == {
        "mutual_funds": Decimal("1440.00"),
        "bonds": Decimal("39299.86"),
        "bank_accounts": Decimal(4500),
    }
    assert body["holdings"][0]["instrument"] == "New"
    assert {h["instrument"]: h["maturity_date"] for h in body["holdings"] if h["type"] == "bonds"} == {
        "New": None,
        "NCD": "2027-05-21",
    }
    assert hist == [{"as_of": "2026-11-30", "total": "45239.86"}]


def test_rebuild_history_adds_mondays_since_the_first_statement(session: Session) -> None:
    setup_portfolio(session)  # first statement: Sat 31 Oct 2026
    networth.save_valuation(session, date(2026, 11, 25))  # a day the worker stored

    assert networth.rebuild_history(session, DAY) == 5  # Mondays 2, 9, 16, 23 and 30 Nov
    assert networth.rebuild_history(session, DAY) == 0
    assert networth.rebuild_history(session, DAY, only_missing=False) == 6  # stored days recomputed too
    days = sorted({v.as_of for v in session.query(Valuation)})
    assert days[0] == date(2026, 11, 2) and len(days) == 6


def test_rebuild_history_writes_in_chunks(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    setup_portfolio(session)
    monkeypatch.setattr(networth, "_INSERT_CHUNK", 3)  # several INSERTs instead of one
    assert networth.rebuild_history(session, DAY) == 5
    expected = networth.positions_for(session, [date(2026, 11, 2), DAY])
    for day, rows in expected.items():
        assert session.query(Valuation).filter_by(as_of=day).count() == len(rows)
    assert session.query(Valuation).count() > 3


def test_fund_classification() -> None:
    from app.domain.classify import fund

    assert fund("NIPPON INDIA ETF GOLD BEES") == ("etf", "gold")
    assert fund("HDFC GOLD ETF FUND OF FUND - DIRECT PLAN") == ("mutual_fund", "gold")
    assert fund("SBI NIFTY 50 ETF") == ("etf", "equity")
    assert fund("G- Sec Jun 2036 Index Fund Direct Growth", "EQUITY") == ("mutual_fund", "debt")
    assert fund("Parag Parikh Flexi Cap Fund", "EQUITY") == ("mutual_fund", "equity")
    assert fund("Some Fund") == ("mutual_fund", "other")


def test_rebuild_endpoint_runs_in_the_background_and_one_at_a_time(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    with session_factory() as s:
        setup_portfolio(s)
        s.commit()
    monkeypatch.setattr(networth_api, "get_session_factory", lambda: session_factory)

    with TestClient(app) as client:
        started = client.post("/api/networth/history/rebuild")
        assert (started.status_code, started.json()) == (202, {"status": "started"})
        with session_factory() as s:
            assert s.query(Valuation).count() >= 5  # a point every Monday since the first statement

        with session_factory() as holder:
            assert not networth.rebuild_busy(holder)
            locks.xact_lock(holder, locks.VALUATIONS)  # another process is writing valuations
            assert client.post("/api/networth/history/rebuild").status_code == 409
