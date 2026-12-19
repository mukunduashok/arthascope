"""NPS statement tests on a synthetic statement that copies the real layout (no personal data)."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.crypto import Cipher
from app.db.models import Account, HoldingSnapshot, Instrument, InvestmentTransaction
from app.parsers import ParseContext, nps

FUND = "NPS TRUST- A/C TEST PENSION FUND"
PAGES = [
    f"""   CENTRAL RECORDKEEPING AGENCY
   NATIONAL PENSION SYSTEM
   Transaction Statement - Tier I
   PRAN 110000000001
   Investment Details as on 28-11-2026
   Scheme Name Total Units Latest NAV Value at NAV XIRR
   {FUND}
   MANAGEMENT LIMITED SCHEME E - TIER I 30.0000 50.0000 1500.00 7.34%
   {FUND}
   MANAGEMENT LIMITED SCHEME G - TIER I 19.8000 25.0000 495.00
   Total 1995.00
""",
    f"""   Date Particulars Uploaded By Total Contribution
   25-Feb-2022 Voluntary Contribution Test Bank 0.00 1000.00 1000.00
   Transaction Details
   DATE Particulars Name of Fund Manager Units NAV Amount
   25-Feb-2022 Contribution Voluntary {FUND}
    Contribution MANAGEMENT LIMITED SCHEME E - TIER I
    POP 20.0000 30.0000 600.00
    {FUND}
    MANAGEMENT LIMITED SCHEME G - TIER I
    POP 20.0000 20.0000 400.00
   01-Sep-2026 Contribution Employer Regular {FUND}
    Contribution - Aug- MANAGEMENT LIMITED SCHEME E - TIER I
    2026 POP 10.0000 48.0000 480.00
   01-Oct-2026 Billing CRA Billing for {FUND}
    Q2, 2026-2027 MANAGEMENT LIMITED SCHEME G - TIER I
    POP (0.2000) 24.0000 (4.80)
   Note:
   1. The 'Investment Details' section gives an overall status.
""",
]


@pytest.fixture
def ctx(session: Session, cipher: Cipher) -> ParseContext:
    return ParseContext(session=session, passwords=[], source_ref="1:m", cipher=cipher)


def test_read_statement_reconciles_units_and_skips_the_contribution_summary_table() -> None:
    st = nps.read_statement(PAGES)

    assert (st.pran, st.tier, st.pfm, st.as_of) == (
        "110000000001",
        "I",
        "TEST PENSION FUND",
        date(2026, 11, 28),
    )
    assert [(t.on, t.type_word, t.scheme, t.units, t.amount) for t in st.transactions] == [
        (date(2022, 2, 25), "Contribution", "E", Decimal(20), Decimal(600)),
        (date(2022, 2, 25), "Contribution", "G", Decimal(20), Decimal(400)),
        (date(2026, 9, 1), "Contribution", "E", Decimal(10), Decimal(480)),
        (date(2026, 10, 1), "Billing", "G", Decimal("-0.2"), Decimal("-4.80")),
    ]


def test_period_statement_without_opening_units_is_accepted_when_rows_are_consistent() -> None:
    # Holdings larger than the period's transactions: earlier units are not in this statement.
    page0 = (
        PAGES[0]
        .replace("30.0000 50.0000 1500.00", "130.0000 50.0000 6500.00")
        .replace("Total 1995.00", "Total 6995.00")
        .replace("NATIONAL PENSION SYSTEM", "NATIONAL   PENSION   SYSTEM")
    )
    st = nps.read_statement([page0, PAGES[1]])
    assert len(st.transactions) == 4


def test_holdings_that_do_not_add_up_to_the_printed_total_are_rejected() -> None:
    with pytest.raises(nps.NpsStatementError):
        nps.read_statement([PAGES[0].replace("Total 1995.00", "Total 1999.00"), PAGES[1]])


def test_period_statement_with_a_misread_row_is_rejected() -> None:
    # Units don't reconcile (period statement) and one row's units x NAV != amount.
    page0 = (
        PAGES[0]
        .replace("30.0000 50.0000 1500.00", "130.0000 50.0000 6500.00")
        .replace("Total 1995.00", "Total 6995.00")
    )
    page1 = PAGES[1].replace("POP 20.0000 20.0000 400.00", "POP 20.0000 20.0000 500.00")
    with pytest.raises(nps.NpsStatementError):
        nps.read_statement([page0, page1])


def test_import_maps_signs_charges_employer_and_is_idempotent(session: Session, ctx: ParseContext) -> None:
    for _ in range(2):  # monthly statements are cumulative
        nps.store_statement(ctx, nps.read_statement(PAGES))
    session.flush()

    rows = session.execute(
        select(
            InvestmentTransaction.kind,
            InvestmentTransaction.amount,
            InvestmentTransaction.charges,
            InvestmentTransaction.details,
        ).order_by(InvestmentTransaction.id)
    ).all()
    assert [tuple(r) for r in rows] == [
        ("contribution", Decimal(-600), Decimal(0), {}),
        ("contribution", Decimal(-400), Decimal(0), {}),
        ("contribution", Decimal(-480), Decimal(0), {"by": "employer"}),
        ("charge", Decimal(0), Decimal("4.80"), {}),
    ]
    acct = session.scalars(select(Account)).one()
    assert (acct.kind, acct.identifier) == ("nps", "110000000001-T1")
    snaps = session.execute(select(Instrument.name, HoldingSnapshot.value).join(Instrument)).all()
    assert sorted(snaps) == [
        ("TEST PENSION FUND SCHEME E - TIER I", Decimal(1500)),
        ("TEST PENSION FUND SCHEME G - TIER I", Decimal(495)),
    ]
    assert session.scalar(select(func.count()).select_from(Instrument)) == 2


def test_uploaded_full_history_statement_is_imported_once(
    session: Session, cipher: Cipher, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.db.models import EmailSource
    from app.ingest import file_import
    from app.parsers.base import PasswordRequiredError

    session.add(
        EmailSource(name="nps", senders=["kcra@kfintech.com"], extra_query="", parser="nps", enabled=True)
    )
    session.flush()
    monkeypatch.setattr(nps, "_layout_pages", lambda _pdf, _pw: PAGES)

    assert (
        file_import.import_file(session, cipher, source_name="nps", filename="nps.pdf", content=b"%PDF-1.7 a")
        == "imported"
    )
    assert (
        file_import.import_file(session, cipher, source_name="nps", filename="nps.pdf", content=b"%PDF-1.7 a")
        == "already_imported"
    )
    sources = set(session.scalars(select(InvestmentTransaction.source)))
    assert sources == {"file"}

    def locked(_pdf: bytes, _pw: list[str]) -> list[str]:
        raise PasswordRequiredError

    monkeypatch.setattr(nps, "_layout_pages", locked)
    assert (
        file_import.import_file(
            session, cipher, source_name="nps", filename="other.pdf", content=b"%PDF-1.7 b"
        )
        == "needs_password"
    )
    with pytest.raises(file_import.FileImportError):
        file_import.import_file(session, cipher, source_name="nope", filename="x.pdf", content=b"%PDF-")


# 2025-26 monthly (financial-year-to-date) statement: the scheme line follows each row's numbers.
ROW_PAGES = [
    """   NATIONAL PENSION SYSTEM
   Transaction Summary I
   Transaction Statement for the Period of Apr 01, 2025 to Oct 31, 2025
   PRAN 110000000002
   Scheme 1 ACME PENSION FUND MANAGEMENT LIMITED SCHEME E - TIER I 50.00%
   Investment Details as on 31-10-2025
   Scheme Name Total Units Latest NAV Value at NAV XIRR
   ACME PENSION FUND MANAGEMENT LIMITED 100.0000 50.0000 5000.00
   SCHEME E - TIER I
   ACME PENSION FUND MANAGEMENT LIMITED 200.0000 25.0000 5000.00
   9.10%
   SCHEME G - TIER I
   Total 10000.00
   15-Apr-2025 Regular Contribution Apr - ACME PENSION 1000.00 0.00 1000.00
   Total 1000.00
   Transaction Details
   Date Transaction Particulars Name of Fund Manager Units NAV Amount
   15-Apr-25 Contribution Employer Regular ACME PENSION FUND MANAGEMENT LIMITED 10.0000 50.0000 500.00
    Contribution - Apr- SCHEME E - TIER I
    2025
    ACME PENSION FUND MANAGEMENT LIMITED 20.0000 25.0000 500.00
    SCHEME G - TIER I
   20-Jul-25 Scheme On account of ACME PENSION FUND MANAGEMENT LIMITED (2.0000) 50.0000 (100.00)
    Rebalancing of Assets SCHEME E - TIER I
    ACME PENSION FUND MANAGEMENT LIMITED 4.0000 25.0000 100.00
    SCHEME G - TIER I
"""
]

# 2024-25 statement: schemes side by side; a NAV's position says which scheme a partial row is for.
COLUMN_PAGES = [
    """   NATIONAL PENSION SYSTEM
   Transaction Statement-Tier I
   Transaction Statement for the Period of Apr 01, 2024 to Nov 30, 2024
   PRAN 110000000003
   Account Summary as of Nov 30, 2024
   ACME PENSION FUND MANAGEMENT LIMITED 107.9000 50.0000 5395.00
   SCHEME E - TIER I
   ACME PENSION FUND MANAGEMENT LIMITED 203.8000 25.0000 5095.00
   SCHEME G - TIER I
   Total 10490.00
                        SCHEME E - TIER I SCHEME G - TIER I
   Date    Particulars
                        Amount Units Amount Units
                                  NAV             NAV
             Opening Balance              100.0000        200.0000
    15-May-24 Employer Regular -   500.00 10.0000 500.00 20.0000
            Contribution for Apr-
                2024               50.0000         25.0000
    20-Jul-24 Billing for Q1 2024- (10.00) (5.00) (0.1000) (5.00) (0.2000)
                2025
                                   50.0000         25.0000
     21-Jul-24 On account of  -                   (400.00) (16.0000)
           Rebalancing of Assets
                                                   25.0000
     22-Jul-24 On account of  -  (100.00) (2.0000)
           Rebalancing of Assets
                                   50.0000
            Closing Units          107.9000        203.8000
"""
]


def test_period_statement_with_scheme_after_the_numbers() -> None:
    st = nps.read_statement(ROW_PAGES)

    assert (st.pran, st.tier, st.pfm, st.as_of) == (
        "110000000002",
        "I",
        "ACME PENSION FUND",
        date(2025, 10, 31),
    )
    assert [(t.on, t.type_word, t.particulars, t.scheme, t.units, t.amount) for t in st.transactions] == [
        (date(2025, 4, 15), "Contribution", "Employer Regular", "E", Decimal(10), Decimal(500)),
        (date(2025, 4, 15), "Contribution", "Employer Regular", "G", Decimal(20), Decimal(500)),
        (date(2025, 7, 20), "Scheme", "On account of", "E", Decimal(-2), Decimal(-100)),
        (date(2025, 7, 20), "Scheme", "On account of", "G", Decimal(4), Decimal(100)),
    ]


def test_column_statement_maps_partial_rows_by_nav_position_and_reconciles_units() -> None:
    st = nps.read_statement(COLUMN_PAGES)

    assert (st.tier, st.pfm, st.as_of) == ("I", "ACME PENSION FUND", date(2024, 11, 30))
    assert st.opening_units == {"E": Decimal(100), "G": Decimal(200)}
    assert [(t.on, t.type_word, t.scheme, t.units, t.nav, t.amount) for t in st.transactions] == [
        (date(2024, 5, 15), "Contribution", "E", Decimal(10), Decimal(50), Decimal(500)),
        (date(2024, 5, 15), "Contribution", "G", Decimal(20), Decimal(25), Decimal(500)),
        (date(2024, 7, 20), "Billing", "E", Decimal("-0.1"), Decimal(50), Decimal(-5)),
        (date(2024, 7, 20), "Billing", "G", Decimal("-0.2"), Decimal(25), Decimal(-5)),
        (date(2024, 7, 21), "Scheme", "G", Decimal(-16), Decimal(25), Decimal(-400)),
        (date(2024, 7, 22), "Scheme", "E", Decimal(-2), Decimal(50), Decimal(-100)),
    ]
    assert nps._units_reconcile(st)


def test_column_statement_with_a_misread_row_is_rejected() -> None:
    with pytest.raises(nps.NpsStatementError):
        nps.read_statement([COLUMN_PAGES[0].replace("(16.0000)", "(15.0000)")])
