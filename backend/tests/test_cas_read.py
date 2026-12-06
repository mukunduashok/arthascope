"""CAS and text readers need no database: layout or template regressions show up here."""

from datetime import date
from decimal import Decimal

import pytest

from app.db.enums import InvestmentTxnKind
from app.parsers import cas_demat, cas_mf, cas_nsdl
from app.parsers.text import day, money, number, required_day
from tests.test_cas_parser import DEMAT_FOLIO, HDFC_FLEXI, NSDL_PAGES, PAN, SOA_FOLIO, cams, cdsl, mf


def test_read_mf_normalises_folios_and_keeps_the_rows_that_matter() -> None:
    st = cas_mf.read_mf(cams([SOA_FOLIO, DEMAT_FOLIO]))

    assert st.to == date(2026, 11, 27)
    assert [f.folio for f in st.folios] == ["1234567/26", "7654321/29"]
    folio = st.folios[0]
    assert (folio.pan, folio.holder, folio.amc) == (PAN, "Test User", "HDFC Mutual Fund")
    scheme = folio.schemes[0]
    assert (scheme.isin, scheme.units, scheme.as_of, scheme.units_mismatch) == (
        HDFC_FLEXI,
        Decimal("757.025"),
        date(2026, 11, 27),
        False,
    )
    # The "***Cancelled***" marker row has neither amount nor units and is dropped.
    assert [(t.on, t.kind) for t in scheme.transactions] == [
        (date(2026, 1, 5), InvestmentTxnKind.SIP),
        (date(2026, 1, 5), InvestmentTxnKind.TAX),
        (date(2026, 1, 5), InvestmentTxnKind.TAX),
    ]


def test_read_demat_separates_sections_and_normalises_identifiers() -> None:
    st = cas_demat.read_demat(cdsl([mf(HDFC_FLEXI, "10")], [mf(HDFC_FLEXI, "5", folio="1111 / 22")]))

    assert st.as_of == date(2026, 10, 31)
    demat, folios = st.accounts
    assert demat.identifier == "1208160000012345"
    assert demat.holder == cas_demat.Holder(PAN, "Test User")
    assert [(e.isin, e.nse_symbol, e.held.units) for e in demat.equities] == [
        ("INE009A01021", "INFY", Decimal(10))
    ]
    assert [f.held.units for f in demat.funds] == [Decimal(10)]
    assert folios.dp_id is None
    assert [f.folio for f in folios.funds] == ["1111/22"]
    assert st.holder == demat.holder


def test_a_redeemed_demat_line_reads_as_zero_units_and_a_bond_name_is_not_a_quantity() -> None:
    assert cas_demat._printed_units(Decimal("9.57"), Decimal(995), Decimal(0)) == Decimal(0)
    assert cas_demat._printed_units(Decimal("9.57"), Decimal(995), Decimal(11940)) == Decimal(12)
    assert cas_demat._printed_units(Decimal(10), Decimal(1500), Decimal(15000)) == Decimal(10)


def test_nsdl_section_reads_without_a_database() -> None:
    section = cas_nsdl.read_nsdl_section(NSDL_PAGES)

    assert section is not None
    assert (section.dp_name, section.dp_id, section.client_id) == (
        "TEST SECURITIES PRIVATE LIMITED",
        "IN123456",
        "12345678",
    )
    assert [h.isin for h in section.holdings] == ["INE000A07011", "INE000B15012", "INE000C07246"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("₹1,23,456.50", Decimal("123456.50")),
        ("(1,234.00)", Decimal("-1234.00")),
        ("-5.5 units", Decimal("-5.5")),
        ("none", None),
        (None, None),
    ],
)
def test_money_reads_the_first_number(text: str | None, expected: Decimal | None) -> None:
    assert money(text) == expected


def test_number_and_dates_are_strict_where_the_document_must_have_them() -> None:
    assert number("1,234.5000") == Decimal("1234.5000")
    with pytest.raises(ValueError, match="Not a number"):
        number("n/a")
    assert day("12-Feb-2028") == day("2028-02-12") == day(date(2028, 2, 12)) == date(2028, 2, 12)
    assert day("9th December 2024") == date(2024, 12, 9)
    assert day("soon") is None
    with pytest.raises(ValueError, match="Not a date"):
        required_day("soon")
