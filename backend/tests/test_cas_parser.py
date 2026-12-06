"""CAS parser tests on synthetic casparser output (shaped like real statements; no personal data)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from casparser.types import CASData, Equity, NSDLCASData
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.crypto import Cipher
from app.db.enums import AccountKind, InstitutionKind
from app.db.models import Account, HoldingSnapshot, Instrument, InvestmentTransaction, Person, Price
from app.domain import classify, reconcile, resolve
from app.ingest.message import Attachment, FetchedEmail
from app.parsers import ParseContext, PasswordRequiredError, cas, cas_demat, cas_mf, cas_nsdl, pdf
from app.parsers.pdf import LayoutPages
from app.parsers.text import day

PAN = "ABCPE1234F"
SPOUSE_PAN = "XYZPS9876K"
HDFC_FLEXI = "INF179K01VX0"
ICICI_LIQUID = "INF109K012M7"


def txn(
    day: str, kind: str, amount: str | None, units: str | None, balance: str | None, desc: str = ""
) -> dict[str, Any]:
    return {
        "date": day,
        "description": desc or kind,
        "amount": amount,
        "units": units,
        "nav": None,
        "balance": balance,
        "type": kind,
        "dividend_rate": None,
        "gift_folio": None,
    }


def scheme(
    isin: str, close: str, value_date: str, transactions: list[dict[str, Any]], name: str = ""
) -> dict[str, Any]:
    return {
        "scheme": name or f"{isin} Fund - Direct Plan - Growth",
        "advisor": "INA000000000",
        "rta_code": "X1",
        "rta": "CAMS",
        "type": "EQUITY",
        "isin": isin,
        "amfi": None,
        "nominees": [],
        "open": "0",
        "close": close,
        "close_calculated": close,
        "valuation": {"date": value_date, "nav": "100", "cost": None, "value": str(Decimal(close) * 100)},
        "transactions": transactions,
    }


def cams(folios: list[dict[str, Any]], pan: str = PAN) -> CASData:
    return CASData.model_validate(
        {
            "statement_period": {"from": "01-Jan-2020", "to": "27-Nov-2026"},
            "folios": [
                {
                    "folio": f["folio"],
                    "amc": "HDFC Mutual Fund",
                    "name": "Test User",
                    "PAN": pan,
                    "KYC": "OK",
                    "PANKYC": "OK",
                    "schemes": f["schemes"],
                }
                for f in folios
            ],
            "investor_info": {"name": "Test User", "email": "t@example.com", "address": "-", "mobile": "-"},
            "cas_type": "DETAILED",
            "file_type": "CAMS",
            "parse_warnings": [],
        }
    )


def mf(isin: str, units: str, folio: str | None = None) -> dict[str, Any]:
    return {
        "name": f"{isin} Fund",
        "isin": isin,
        "amfi": None,
        "type": "EQUITY",
        "balance": units,
        "nav": "100",
        "value": str(Decimal(units) * 100),
        "avg_cost": None,
        "total_cost": None,
        "ucc": None,
        "folio": folio,
        "pnl": None,
        "return": None,
    }


def cdsl(demat_mfs: list[dict[str, Any]], folio_mfs: list[dict[str, Any]], pan: str = PAN) -> NSDLCASData:
    owners = [{"name": "Test User", "PAN": pan}]
    return NSDLCASData.model_validate(
        {
            "statement_period": {"from": "01-Oct-2026", "to": "31-Oct-2026"},
            "file_type": "CDSL",
            "investor_info": {"name": "Test User", "email": "t@example.com", "address": "-", "mobile": "-"},
            "nps": None,
            "parse_warnings": [],
            "accounts": [
                {
                    "name": "ZERODHA BROKING LTD",
                    "type": "CDSL Demat Account",
                    "dp_id": "12081600",
                    "client_id": "00012345",
                    "folios": 0,
                    "balance": "0",
                    "owners": owners,
                    "equities": [
                        {
                            "name": "INFOSYS LTD",
                            "isin": "INE009A01021",
                            "num_shares": "10",
                            "price": "1500",
                            "value": "15000",
                            "symbol": "INFY",
                            "exchange": "NSE",
                        }
                    ],
                    "mutual_funds": demat_mfs,
                    "bonds": [],
                },
                {
                    "name": "Mutual Fund Folios",
                    "type": "Mutual Fund Folios",
                    "dp_id": None,
                    "client_id": None,
                    "folios": len(folio_mfs),
                    "balance": "0",
                    "owners": owners,
                    "equities": [],
                    "mutual_funds": folio_mfs,
                    "bonds": [],
                },
            ],
        }
    )


# One SoA folio and one folio that is really the demat holding (units 302.519 on 31 Oct, +45.98 SIP on 5 Nov).
SOA_FOLIO = {
    "folio": "1234567 / 26",
    "schemes": [
        scheme(
            HDFC_FLEXI,
            "757.025",
            "2026-11-27",
            [
                txn("2026-01-05", "PURCHASE_SIP", "4999.75", "757.025", "757.025"),
                txn("2026-01-05", "STAMP_DUTY_TAX", "0.25", None, None),
                txn("2026-01-05", "STAMP_DUTY_TAX", "0.25", None, None),
                txn("2026-02-01", "MISC", None, None, None, "***Cancelled***"),
            ],
        )
    ],
}
DEMAT_FOLIO = {
    "folio": "7654321 / 29",
    "schemes": [
        scheme(
            HDFC_FLEXI,
            "348.499",
            "2026-11-27",
            [
                txn("2026-03-05", "PURCHASE", "30000", "302.519", "302.519"),
                txn("2026-11-05", "PURCHASE_SIP", "5000", "45.980", "348.499"),
                txn("2026-11-20", "REDEMPTION", "-1000", "-0.0", "348.499"),
            ],
        )
    ],
}


@pytest.fixture
def ctx(session: Session, cipher: Cipher) -> ParseContext:
    return ParseContext(session=session, passwords=["pw"], source_ref="1:msg", cipher=cipher)


def store_mf(ctx: ParseContext, data: CASData) -> None:
    cas_mf.store_mf(ctx, cas_mf.read_mf(data))


def store_demat(ctx: ParseContext, data: NSDLCASData) -> None:
    cas_demat.store_demat(ctx, cas_demat.read_demat(data))


def import_cas(ctx: ParseContext, data: CASData | NSDLCASData) -> None:
    if isinstance(data, CASData):
        store_mf(ctx, data)
    else:
        store_demat(ctx, data)
    reconcile.link_demat_mutual_funds(ctx.session)
    ctx.session.flush()


def txns(session: Session) -> list[tuple[str, Decimal, Decimal | None]]:
    rows = session.execute(
        select(
            InvestmentTransaction.kind, InvestmentTransaction.amount, InvestmentTransaction.units
        ).order_by(InvestmentTransaction.trade_date, InvestmentTransaction.id)
    )
    return [(k, a, u) for k, a, u in rows]


def holdings(session: Session) -> dict[tuple[str, str], Decimal | None]:
    """(account kind, as_of) -> units, for the HDFC flexi cap instrument."""
    rows = session.execute(
        select(Account.kind, Account.identifier, HoldingSnapshot.as_of, HoldingSnapshot.units)
        .join(Account, HoldingSnapshot.account_id == Account.id)
        .join(Instrument, HoldingSnapshot.instrument_id == Instrument.id)
        .where(Instrument.isin == HDFC_FLEXI)
    )
    return {(f"{k}:{ident}", str(as_of)): units for k, ident, as_of, units in rows}


def test_cams_cas_maps_folios_transactions_signs_and_snapshots(session: Session, ctx: ParseContext) -> None:
    import_cas(ctx, cams([SOA_FOLIO]))

    assert txns(session) == [
        ("sip", Decimal("-4999.75"), Decimal("757.025")),
        ("tax", Decimal("-0.25"), None),
        ("tax", Decimal("-0.25"), None),  # two identical same-day rows both kept; cancelled row skipped
    ]
    acct = session.scalars(select(Account)).one()
    assert (acct.kind, acct.identifier) == (AccountKind.MF_FOLIO, "1234567/26")
    assert holdings(session) == {("mf_folio:1234567/26", "2026-11-27"): Decimal("757.025")}
    assert session.scalar(select(Price.price)) == Decimal(100)
    tx = session.scalars(select(InvestmentTransaction)).first()
    assert tx is not None and (tx.source, tx.source_ref) == ("gmail", "1:msg")


def test_reimport_is_idempotent_and_respects_deleted_rows(session: Session, ctx: ParseContext) -> None:
    import_cas(ctx, cams([SOA_FOLIO]))
    first = session.scalars(select(InvestmentTransaction).order_by(InvestmentTransaction.id)).first()
    assert first is not None
    first.deleted_at = datetime.now(UTC)  # user deleted it
    session.flush()

    import_cas(ctx, cams([SOA_FOLIO]))

    assert session.scalar(select(func.count()).select_from(InvestmentTransaction)) == 3
    session.refresh(first)
    assert first.deleted_at is not None


def test_same_pan_is_one_person_and_pan_is_not_stored(session: Session, ctx: ParseContext) -> None:
    import_cas(ctx, cams([SOA_FOLIO]))
    import_cas(ctx, cams([DEMAT_FOLIO], pan=SPOUSE_PAN))
    import_cas(ctx, cdsl([], []))

    people = session.scalars(select(Person).order_by(Person.id)).all()
    assert [(p.relation, p.is_primary, p.pan_last4) for p in people] == [
        ("self", True, "234F"),
        ("other", False, "876K"),
    ]
    assert all(PAN not in (p.pan_hmac or "") for p in people)


def test_cdsl_non_demat_folio_is_the_same_account_as_cams(session: Session, ctx: ParseContext) -> None:
    import_cas(ctx, cams([SOA_FOLIO]))
    import_cas(ctx, cdsl([], [mf(HDFC_FLEXI, "757.025", folio="1234567/26")]))

    assert session.scalar(select(func.count()).select_from(Account).where(Account.kind == "mf_folio")) == 1
    assert holdings(session) == {
        ("mf_folio:1234567/26", "2026-10-31"): Decimal("757.025"),
        ("mf_folio:1234567/26", "2026-11-27"): Decimal("757.025"),
    }


def test_a_demat_is_one_account_whatever_the_dp_is_called(session: Session) -> None:
    old, new = (resolve.institution(session, n, InstitutionKind.BROKER) for n in ("FOURDEGREEWATER", "WINT"))
    first = resolve.account(
        session, kind=AccountKind.DEMAT, identifier="IN3046", name="a", owner_id=None, institution_id=old.id
    )
    again = resolve.account(
        session, kind=AccountKind.DEMAT, identifier="IN3046", name="b", owner_id=None, institution_id=new.id
    )
    assert again.id == first.id


@pytest.mark.parametrize("cdsl_first", [False, True])
def test_demat_mf_is_merged_into_the_exactly_matching_cams_folio(
    session: Session, ctx: ParseContext, cdsl_first: bool
) -> None:
    other_demat = mf(ICICI_LIQUID, "10.000")  # no CAMS folio holds it: stays in demat
    steps = [cams([SOA_FOLIO, DEMAT_FOLIO]), cdsl([mf(HDFC_FLEXI, "302.519"), other_demat], [])]
    for data in reversed(steps) if cdsl_first else steps:
        import_cas(ctx, data)

    # 302.519 on 31 Oct = CAMS folio /29 (348.499 on 27 Nov minus the 45.98-unit SIP on 5 Nov).
    assert holdings(session) == {
        ("mf_folio:1234567/26", "2026-11-27"): Decimal("757.025"),
        ("mf_folio:7654321/29", "2026-11-27"): Decimal("348.499"),
        ("mf_folio:7654321/29", "2026-10-31"): Decimal("302.519"),
    }
    folio = session.scalars(select(Account).where(Account.identifier == "7654321/29")).one()
    demat = session.scalars(select(Account).where(Account.kind == "demat")).one()
    assert folio.details == {"demat_account_id": demat.id}
    in_demat = session.scalars(select(HoldingSnapshot).where(HoldingSnapshot.account_id == demat.id)).all()
    assert len(in_demat) == 2  # the stock and the unmatched liquid fund


def test_linking_only_considers_the_funds_it_is_given(session: Session, ctx: ParseContext) -> None:
    store_mf(ctx, cams([SOA_FOLIO, DEMAT_FOLIO]))
    store_demat(ctx, cdsl([mf(HDFC_FLEXI, "302.519")], []))
    liquid = Instrument(kind="mutual_fund", name="ICICI LIQUID", isin=ICICI_LIQUID, asset_class="debt")
    session.add(liquid)
    session.flush()

    reconcile.link_demat_mutual_funds(session, {liquid.id})
    assert ("demat:1208160000012345", "2026-10-31") in holdings(session)

    reconcile.link_demat_mutual_funds(session)
    assert ("mf_folio:7654321/29", "2026-10-31") in holdings(session)


def test_demat_mf_with_no_exact_match_is_kept_separate(session: Session, ctx: ParseContext) -> None:
    import_cas(ctx, cams([SOA_FOLIO, DEMAT_FOLIO]))
    import_cas(ctx, cdsl([mf(HDFC_FLEXI, "300.000")], []))

    assert ("demat:1208160000012345", "2026-10-31") in holdings(session)


def email_with(filename: str, content: bytes) -> FetchedEmail:
    return FetchedEmail(
        gmail_id="m",
        received_at=datetime(2026, 11, 8, tzinfo=UTC),
        sender="eCAS@cdslstatement.com",
        subject="CAS",
        text="",
        html="",
        attachments=[Attachment(filename, "text/plain", content)],
    )


def test_pdfs_are_found_by_content_and_the_nsdl_section_uses_the_password_that_opened_them(
    session: Session, cipher: Cipher, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[list[str]] = []

    def read_cas(_pdf: bytes, passwords: list[str]) -> tuple[NSDLCASData, str]:
        assert passwords == ["MYPAN", "SPOUSEPAN"]
        return cdsl([], []), "SPOUSEPAN"

    def layout_pages(_pdf: bytes, passwords: list[str]) -> LayoutPages:
        opened.append(passwords)
        return LayoutPages(NSDL_PAGES, passwords[0])

    monkeypatch.setattr(pdf, "read_cas", read_cas)
    monkeypatch.setattr(pdf, "layout_pages", layout_pages)
    ctx = ParseContext(session=session, passwords=["MYPAN", "SPOUSEPAN"], source_ref="1:m", cipher=cipher)

    assert cas.parse(email_with("statement.bin", b"%PDF-1.7 ..."), ctx) is True
    assert opened == [["SPOUSEPAN"]]
    assert (
        session.scalar(select(func.count()).select_from(Account).where(Account.identifier.like("IN%"))) == 1
    )
    assert cas.parse(email_with("logo.png", b"\x89PNG"), ctx) is False


def test_a_pdf_that_needs_a_password_or_is_not_a_cas(
    session: Session, cipher: Cipher, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = ParseContext(session=session, passwords=["x"], source_ref="1:m", cipher=cipher)

    def locked(_pdf: bytes, _passwords: list[str]) -> None:
        raise PasswordRequiredError

    monkeypatch.setattr(pdf, "read_cas", locked)
    with pytest.raises(PasswordRequiredError):
        cas.parse(email_with("a.pdf", b"%PDF-"), ctx)

    monkeypatch.setattr(pdf, "read_cas", lambda _pdf, _passwords: None)
    assert cas.parse(email_with("capital-gains.pdf", b"%PDF-"), ctx) is False


def test_bond_and_etf_classification() -> None:
    assert classify.bond_kind("IN0020200013", "SGB 2028 SR-IV") == ("sgb", "gold")
    assert classify.bond_kind("IN0020230011", "GOI 7.18% 2033") == ("government_security", "debt")
    assert classify.equity_kind("INF204KB17I5", "NIPPON INDIA ETF GOLD BEES") == ("etf", "gold")
    assert classify.equity_kind("INE009A01021", "INFOSYS LTD") == ("stock", "equity")
    assert classify.equity_kind("INE389Z07013", "PCPL 9.57 10062025") == ("bond", "debt")
    assert classify.equity_kind("INE183W23014", "IRB INVIT FUND # INFRASTRUCTURE INVESTMENT TR") == (
        "invit",
        "alternative",
    )
    assert day("12-Feb-2028") == date(2028, 2, 12)


def demat_statement(to: str, equities: list[Equity], folio_mfs: list[dict[str, Any]] | None = None) -> Any:
    data = cdsl([], folio_mfs or [])
    data.statement_period.to = to
    data.accounts[0].equities = equities
    return data


def equity(isin: str, name: str, units: str, price: str, value: str) -> Equity:
    return Equity(name=name, isin=isin, num_shares=Decimal(units), price=Decimal(price), value=Decimal(value))


def snapshot_units(session: Session, name: str) -> list[tuple[str, Decimal | None]]:
    rows = session.execute(
        select(HoldingSnapshot.as_of, HoldingSnapshot.units)
        .join(Instrument, HoldingSnapshot.instrument_id == Instrument.id)
        .where(Instrument.name == name)
        .order_by(HoldingSnapshot.as_of)
    )
    return [(str(d), u) for d, u in rows]


def test_ncd_among_equities_gets_real_units_maturity_and_closes_when_redeemed(
    session: Session, ctx: ParseContext
) -> None:
    ncd = "PCPL 9.57 10062025"  # casparser reads the 9.57 coupon as the quantity
    infosys = equity("INE009A01021", "INFOSYS LTD", "10", "1500", "15000")
    import_cas(
        ctx,
        demat_statement("30-Apr-2025", [infosys, equity("INE389Z07013", ncd, "9.57", "995", "11940")]),
    )
    import_cas(
        ctx,
        demat_statement("31-Oct-2025", [equity("INE389Z07013", ncd, "9.57", "10000", "0")]),
    )

    bond = session.scalars(select(Instrument).where(Instrument.name == ncd)).one()
    assert (bond.kind, bond.asset_class) == ("bond", "debt")
    assert bond.maturity_date == date(2025, 6, 10)
    assert bond.terms == {"coupon_rate": "9.57"}
    assert snapshot_units(session, ncd) == [("2025-04-30", Decimal(12)), ("2025-10-31", Decimal(0))]
    assert snapshot_units(session, "INFOSYS LTD") == [("2025-04-30", Decimal(10)), ("2025-10-31", Decimal(0))]
    assert session.scalars(select(Price.price).where(Price.instrument_id == bond.id)).all() == [Decimal(995)]


def test_statement_corrects_the_kind_stored_by_an_earlier_version(
    session: Session, ctx: ParseContext
) -> None:
    etf = mf("INF109KC1XX0", "10")
    etf["name"] = "LTD#ICICI PRU MF-ICICI PRUENTIAL GOLD EXCHANGE"  # cut off by the depository
    session.add(
        Instrument(
            kind="mutual_fund",
            name="ICICI Prudential Gold ETF",
            isin=etf["isin"],
            asset_class="gold",
            terms={},
        )
    )
    import_cas(ctx, cdsl([etf], []))

    assert session.scalars(select(Instrument.kind).where(Instrument.isin == "INF109KC1XX0")).one() == "etf"


def test_folio_missing_from_a_later_statement_is_closed(session: Session, ctx: ParseContext) -> None:
    kept, sold = mf(HDFC_FLEXI, "10", folio="1111"), mf(ICICI_LIQUID, "5", folio="2222")
    import_cas(ctx, demat_statement("31-Aug-2026", [], [kept, sold]))
    import_cas(ctx, demat_statement("31-Oct-2026", [], [kept]))

    folio = session.scalars(select(Account.id).where(Account.identifier == "2222")).one()
    units = session.scalars(
        select(HoldingSnapshot.units)
        .where(HoldingSnapshot.account_id == folio)
        .order_by(HoldingSnapshot.as_of)
    ).all()
    assert units == [Decimal(5), Decimal(0)]


NSDL_PAGES = [
    """   CDSL Demat Accounts                 1,500.00
   NSDL Demat Accounts                30,642.00
   Mutual Fund Folios                      0.00
   Total Portfolio Value              32,142.00""",
    """   NSDL Demat Accounts
   DP Name : TEST SECURITIES PRIVATE LIMITED DP ID : IN123456 CLIENT ID : 12345678""",
    """   Portfolio Value ` 1,500.00 as on 31-10-2026
   ISIN          Security                 Date        Op. Bal  Credit  Debit  Cl. Bal
   INE000A07011  ACME LIMITED 10 NCD      14-10-2026  0        2       --     2
   INE000A07011                                 2   10000   20,000.00
   INE000B15012  SERIES A1 PTC                  1   10000   10,000.00
   INE000C07246                                 2     321      642.00
   Portfolio Value ` 30,642.00 as on 31-10-2026""",
]


def test_nsdl_section_of_cdsl_cas_is_read_and_verified_against_its_total(
    session: Session, ctx: ParseContext
) -> None:
    statement = cas_demat.read_demat(cdsl([], []))
    cas_demat.store_demat(ctx, statement)
    section = cas_nsdl.read_nsdl_section(NSDL_PAGES)
    assert section is not None
    cas_nsdl.store_nsdl_section(ctx, section, statement)
    session.flush()

    demat = session.scalars(select(Account).where(Account.identifier == "IN12345612345678")).one()
    rows = session.execute(
        select(Instrument.isin, Instrument.kind, HoldingSnapshot.units, HoldingSnapshot.value)
        .join(Instrument, HoldingSnapshot.instrument_id == Instrument.id)
        .where(HoldingSnapshot.account_id == demat.id)
        .order_by(Instrument.isin)
    ).all()
    assert [tuple(r) for r in rows] == [
        ("INE000A07011", "bond", Decimal(2), Decimal(20000)),  # the transaction row is not a holding
        ("INE000B15012", "bond", Decimal(1), Decimal(10000)),
        ("INE000C07246", "bond", Decimal(2), Decimal(642)),
    ]
    assert demat.owner_id is not None


def test_nsdl_section_is_skipped_when_rows_do_not_add_up() -> None:
    broken = [*NSDL_PAGES[:2], NSDL_PAGES[2].replace("642.00", "600.00")]
    assert cas_nsdl.read_nsdl_section(broken) is None
    assert cas_nsdl.read_nsdl_section([NSDL_PAGES[2]]) is None  # no NSDL account in the summary
