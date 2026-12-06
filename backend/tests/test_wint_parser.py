"""Wint parser tests on synthetic emails that copy the real layouts (no personal data)."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import Cipher
from app.db.models import Account, Instrument, InvestmentTransaction
from app.ingest.message import FetchedEmail
from app.parsers import ParseContext, wint
from app.parsers.text import labelled_values, lines

ISIN = "INE000Q07871"


def html(*rows: str) -> str:
    return (
        "<html><head><style>body{margin:0}</style></head><body><table>"
        + "".join(f"<tr><td>{r}</td></tr>" for r in rows)
        + "</table></body></html>"
    )


RECEIPT = html(
    "Hey Test User,",
    "Order ID",
    "3355105",
    "PRODUCT NAME",
    "Midland Microfin",
    "ISIN",
    ISIN,
    "SECURITY NAME",
    "MIDLAND MICROFIN LIMITED 12 NCD 12FB28 FVRS10000",
    "SECURITY NATURE",
    "Senior Secured Bond",
    "COUPON RATE",
    "12%",
    "YTM RATE",
    "(YTM AFTER BROKERAGE)",
    "11.35%",
    "FACE VALUE PER UNIT",
    "₹10000",
    "PRINCIPAL REPAYMENT",
    "At Maturity",
    "INTEREST PAYMENT DATE",
    "At Maturity",
    "MATURITY DATE",
    "12-Feb-2028",
    "NUMBER OF UNITS",
    "2",
    "ORDER DATE AND TIME",
    "13-Nov-2026 8:41 AM",
    "CLEAN PRICE PER UNIT",
    "₹10049.93",
    "TOTAL ACCRUED INTEREST",
    "₹6.58",
    "BROKERAGE",
    "(INCLUSIVE OF GST)",
    "₹0",
    "STAMP DUTY",
    "(TO BE PAID BY BUYER)",
    "₹0",
    "TOTAL INVESTMENT AMOUNT",
    "(INCLUSIVE OF STAMP DUTY AND BROKERAGE)",
    "₹20,106.44",
    "BUYER SETTLEMENT DETAILS",
    "DP ID: IN000001",
    "CLIENT ID: 00000001",
)
MONTHLY = html(
    "Hey Test User,",
    "₹107.47",
    "Interest credited to your Demat-linked bank account.",
    "Bond:",
    "Credit Wise",
    "Interest:",
    "Monthly",
    "Payout Date:",
    "19-Nov-2026",
    "the details",
    "Interest amount(Pre-TDS)",
    "₹119.4",
    "TDS deducted",
    "₹11.93",
    "ISIN",
    "INE000N07011",
    "Next payout date",
    "19-Dec-2026",
)
AMORTISED = html(
    "Hey Test User,",
    "Amortised Principal and Monthly",
    "Interest",
    "for your investment in Whizdm Finance Pool has been credited to your&nbsp;",
    "Principal amount credited",
    "₹812.55",
    "Interest amount (Pre-TDS)",
    "₹64.2",
    "TDS deducted",
    "₹6.42",
    "ISIN",
    "INE000F15012",
    "Interest amount credited",
    "₹57.78",
    "Date of payout",
    "05-Nov-2026",
)
MATURED = html(
    "Congratulations Test User,",
    "Your investment in",
    "MoneyBoxx",
    "has",
    "matured,",
    "Principal repaid",
    "₹10000",
    "Interest amount (Pre-TDS)",
    "₹98.63",
    "TDS deducted",
    "₹9",
    "ISIN",
    "INE000X07011",
    "Date of payout",
    "11-Nov-2026",
)


def email(subject: str, body: str, gmail_id: str = "m1") -> FetchedEmail:
    return FetchedEmail(
        gmail_id=gmail_id,
        received_at=datetime(2026, 11, 20, tzinfo=UTC),
        sender="transactions@wintwealth.com",
        subject=subject,
        text="",
        html=body,
    )


@pytest.fixture
def ctx(session: Session, cipher: Cipher) -> ParseContext:
    return ParseContext(session=session, passwords=[], source_ref="2:m1", cipher=cipher)


def txns(session: Session) -> list[tuple[str, str, Decimal, Decimal | None]]:
    rows = session.execute(
        select(
            Instrument.isin,
            InvestmentTransaction.kind,
            InvestmentTransaction.amount,
            InvestmentTransaction.units,
        )
        .join(Instrument, InvestmentTransaction.instrument_id == Instrument.id)
        .order_by(InvestmentTransaction.id)
    )
    return [tuple(r) for r in rows]  # type: ignore[misc]


def test_order_receipt_creates_bond_terms_and_buy(session: Session, ctx: ParseContext) -> None:
    assert wint.parse(email("Your order receipt for Midland Microfin is here", RECEIPT), ctx) is True
    assert wint.parse(email("Your order receipt for Midland Microfin is here", RECEIPT), ctx) is True  # again

    assert txns(session) == [(ISIN, "buy", Decimal("-20106.44"), Decimal(2))]
    bond = session.scalars(select(Instrument)).one()
    assert (bond.name, bond.kind, bond.maturity_date) == ("Midland Microfin", "bond", date(2028, 2, 12))
    assert bond.terms["coupon_rate_pct"] == "12" and bond.terms["face_value"] == "10000"
    tx = session.scalars(select(InvestmentTransaction)).one()
    assert (tx.price, tx.details["ytm_pct"], tx.trade_date) == (
        Decimal("10049.93"),
        "11.35",
        date(2026, 11, 13),
    )
    assert session.scalars(select(Account.identifier)).one() == "IN00000100000001"


def test_2024_order_receipt_with_settlement_amount(session: Session, ctx: ParseContext) -> None:
    old = (
        RECEIPT.replace("YTM RATE", "XIRR RATE (YTM)")
        .replace("TOTAL INVESTMENT AMOUNT", "SETTLEMENT AMOUNT")
        .replace("(INCLUSIVE OF STAMP DUTY AND BROKERAGE)", "(INCLUSIVE OF STAMP DUTY)")
    )
    assert wint.parse(email("Your order receipt for Midland Microfin Dec'24 is here", old), ctx) is True
    assert txns(session) == [(ISIN, "buy", Decimal("-20106.44"), Decimal(2))]
    assert session.scalars(select(InvestmentTransaction.details)).one()["ytm_pct"] == "11.35"


def test_interest_principal_and_maturity_credits(session: Session, ctx: ParseContext) -> None:
    wint.parse(email("💸 Just Credited: Monthly Interest for Credit Wise", MONTHLY, "a"), ctx)
    wint.parse(
        email("💸 Just Credited: Amortised Principal and Interest for Whizdm Finance Pool", AMORTISED, "b"),
        ctx,
    )
    wint.parse(email("💸 Asset Matured: Principal and Interest credited for MoneyBoxx", MATURED, "c"), ctx)

    assert txns(session) == [
        ("INE000N07011", "coupon", Decimal("119.40"), None),
        ("INE000N07011", "tax", Decimal("-11.93"), None),
        ("INE000F15012", "principal_repayment", Decimal("812.55"), None),
        ("INE000F15012", "coupon", Decimal("64.20"), None),
        ("INE000F15012", "tax", Decimal("-6.42"), None),
        ("INE000X07011", "maturity", Decimal("10000.00"), None),
        ("INE000X07011", "coupon", Decimal("98.63"), None),
        ("INE000X07011", "tax", Decimal("-9.00"), None),
    ]
    names = {i: n for i, n in session.execute(select(Instrument.isin, Instrument.name))}
    assert names["INE000F15012"] == "Whizdm Finance Pool"
    terms: dict[str | None, dict[str, object]] = {
        i: t for i, t in session.execute(select(Instrument.isin, Instrument.terms))
    }
    assert terms["INE000N07011"]["coupon_frequency"] == "monthly"
    assert "coupon_frequency" not in terms["INE000F15012"]  # the stray "Interest" line is not a frequency
    assert terms["INE000F15012"]["aliases"] == ["Whizdm Finance Pool"]


def test_credit_goes_to_the_account_that_holds_the_bond(session: Session, ctx: ParseContext) -> None:
    wint.parse(email("Your order receipt for Midland Microfin is here", RECEIPT), ctx)
    monthly = MONTHLY.replace("INE000N07011", ISIN)
    wint.parse(email("💸 Just Credited: Monthly Interest for Midland Microfin", monthly, "x"), ctx)

    accounts = set(session.scalars(select(InvestmentTransaction.account_id)))
    assert len(accounts) == 1


def test_isin_placeholder_name_is_replaced(session: Session, ctx: ParseContext) -> None:
    session.add(Instrument(kind="bond", name=ISIN, isin=ISIN, asset_class="debt", terms={}))
    session.flush()
    wint.parse(email("Your order receipt for Midland Microfin is here", RECEIPT), ctx)
    assert session.scalars(select(Instrument.name)).one() == "Midland Microfin"


@pytest.mark.parametrize(
    "subject",
    ["Payment successful for Midland Microfin 🎉", "Live: Earn 11% YTM with 'A-' rated Midland Microfin"],
)
def test_other_wint_emails_are_ignored(session: Session, ctx: ParseContext, subject: str) -> None:
    assert wint.parse(email(subject, RECEIPT), ctx) is False


def test_html_lines_skip_style_and_values_skip_notes() -> None:
    body = lines("", RECEIPT)
    assert "body{margin:0}" not in " ".join(body)
    assert labelled_values(body, {"YTMRATE", "BROKERAGE"}) == {"YTMRATE": "11.35%", "BROKERAGE": "₹0"}


OLD_MONTHLY = html(
    "Hey Test User,",
    "The",
    "Monthly",
    "Interest amount (Pre-TDS)",
    "₹98.63",
    "TDS deducted",
    "₹9.86",
    "Date of payout",
    "9th December 2024",
)


def test_older_credit_without_isin_matches_the_bond_by_its_receipt_name(
    session: Session, ctx: ParseContext
) -> None:
    receipt = RECEIPT.replace("Midland Microfin", "Midland Feb'28")
    wint.parse(email("Your order receipt for Midland Feb'28 is here", receipt), ctx)
    wint.parse(email("💸 Just Credited: Monthly Interest for Midland Feb'28", OLD_MONTHLY, "old"), ctx)
    wint.parse(email("💸 Just Credited: Monthly Interest for Unknown Bond", OLD_MONTHLY, "old2"), ctx)

    rows = session.execute(
        select(Instrument.isin, Instrument.name, InvestmentTransaction.kind, InvestmentTransaction.trade_date)
        .join(Instrument, InvestmentTransaction.instrument_id == Instrument.id)
        .where(InvestmentTransaction.kind == "coupon")
        .order_by(InvestmentTransaction.id)
    ).all()
    assert [tuple(r) for r in rows] == [
        (ISIN, "Midland Feb'28", "coupon", date(2024, 12, 9)),
        (None, "Unknown Bond", "coupon", date(2024, 12, 9)),  # name-only placeholder
    ]
