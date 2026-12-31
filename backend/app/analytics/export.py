"""Transactions as an Excel or PDF file: every row the list's filter matches, under its filters and totals."""

import io
from datetime import date
from decimal import Decimal
from enum import StrEnum

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, Cell
from openpyxl.styles import Font
from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy.orm import Session

from app.analytics.transactions import Filter, Row, Summary, search, summarise
from app.core.time import IST
from app.db.models import Account, Category, Person, Tag


class Format(StrEnum):
    XLSX = "xlsx"
    PDF = "pdf"


# A PDF row takes 2 to 3 ms to lay out and 2,000 rows are 100 pages or more; a longer list belongs in Excel.
MAX_ROWS = {Format.XLSX: 50_000, Format.PDF: 2_000}

TITLE = "ArthaScope transactions"
COLUMNS = ("Date", "Time", "Account", "Description", "Category", "Tags", "Method", "Note", "Amount (INR)")
_MONEY = "#,##0.00"  # Excel number format
_PDF_WIDTHS = (20, 11, 38, 62, 30, 30, 16, 46, 24)  # relative, in column order


class TooManyRowsError(ValueError):
    def __init__(self, *, found: int, limit: int) -> None:
        super().__init__(f"{found} transactions match; a file holds at most {limit}")
        self.found, self.limit = found, limit


def build(session: Session, f: Filter, fmt: Format) -> bytes:
    """The file's bytes. Raises `TooManyRowsError` rather than leave rows out."""
    summary = summarise(session, f)
    limit = MAX_ROWS[fmt]
    if summary.transactions > limit:
        raise TooManyRowsError(found=summary.transactions, limit=limit)
    rows = search(session, f, limit=limit)
    filters = _filters(session, f)
    return _xlsx(filters, summary, rows) if fmt is Format.XLSX else _pdf(filters, summary, rows)


def _day(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def _period(*, since: date | None, until: date | None) -> str:
    if since and until:
        return f"{_day(since)} to {_day(until)}"
    if since:
        return f"From {_day(since)}"
    return f"Until {_day(until)}" if until else "All time"


def _filters(session: Session, f: Filter) -> list[tuple[str, str]]:
    """What the file is limited to, as (label, value) lines; the period is always said."""
    lines = [("Period", _period(since=f.since, until=f.until))]
    if f.owner_id is not None and (person := session.get(Person, f.owner_id)):
        lines.append(("Profile", person.name))
    if f.account_id is not None and (account := session.get(Account, f.account_id)):
        lines.append(("Account", account.display_name))
    if f.uncategorised:
        lines.append(("Category", "Uncategorised"))
    if f.category_id is not None and (category := session.get(Category, f.category_id)):
        lines.append(("Category", category.name))
    if f.untagged:
        lines.append(("Tag", "Untagged"))
    if f.tag_id is not None and (tag := session.get(Tag, f.tag_id)):
        lines.append(("Tag", f"#{tag.name}"))
    if words := " ".join((f.q or "").split()):
        lines.append(("Search", words))
    return lines


def _texts(r: Row) -> tuple[str, str, str, str, str, str, str]:
    """The row's text columns, Time to Note."""
    t = r.txn
    return (
        f"{t.occurred_at.astimezone(IST):%H:%M}" if t.occurred_at else "",
        r.account.display_name,
        r.merchant or t.description,
        r.category or "",
        ", ".join(f"#{tag.name}" for tag in r.tags),
        t.payment_method.upper() if t.payment_method else "",
        t.notes or "",
    )


def _text(sheet: Worksheet, value: str) -> Cell:
    """A cell holding the text as it is: never read as a formula (a description from an email may start
    with "="), and without the control characters a workbook cannot hold."""
    cell = WriteOnlyCell(sheet, ILLEGAL_CHARACTERS_RE.sub("", value))
    cell.data_type = "s"
    return cell


def _formatted(sheet: Worksheet, value: Decimal | date, number_format: str) -> Cell:
    cell = WriteOnlyCell(sheet)
    cell.value = value
    cell.number_format = number_format
    return cell


def _xlsx(filters: list[tuple[str, str]], summary: Summary, rows: list[Row]) -> bytes:
    book = Workbook()
    sheet = book.worksheets[0]
    sheet.title = "Transactions"
    bold = Font(bold=True)

    sheet.append([TITLE])
    sheet["A1"].font = Font(bold=True, size=14)
    for label, value in filters:
        sheet.append([label, _text(sheet, value)])
    sheet.append(["Transactions", summary.transactions])
    for label, amount in (
        ("Money in", summary.money_in),
        ("Money out", summary.money_out),
        ("Net", summary.net),
    ):
        sheet.append([label, _formatted(sheet, amount, _MONEY)])
    sheet.append([])
    sheet.append(COLUMNS)
    header = sheet.max_row
    for cell in sheet[header]:
        cell.font = bold
    sheet.freeze_panes = f"A{header + 1}"

    for r in rows:
        sheet.append(
            [
                _formatted(sheet, r.txn.occurred_on, "dd mmm yyyy"),
                *(_text(sheet, v) for v in _texts(r)),
                _formatted(sheet, r.txn.amount, _MONEY),
            ]
        )
    sheet.auto_filter.ref = f"A{header}:I{sheet.max_row}"
    for column, width in zip("ABCDEFGHI", (14, 8, 28, 44, 22, 24, 10, 40, 16), strict=True):
        sheet.column_dimensions[column].width = width

    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _inr(amount: Decimal) -> str:
    """-150000.5 → "-1,50,000.50": Indian grouping (thousands, then lakhs and crores in twos)."""
    whole, paise = f"{abs(amount):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = [head[max(end - 2, 0) : end] for end in range(len(head), 0, -2)][::-1]
    return f"{'-' if amount < 0 else ''}{','.join([*groups, tail])}.{paise}"


# Bullet, rupee sign, dashes, curly quotes and the ellipsis.
_PLAIN = str.maketrans(
    {
        "\u2022": "*",
        "\u20b9": "Rs. ",
        "\u2013": "-",
        "\u2014": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2026": "...",
    }
)


def _latin(text: str) -> str:
    """The PDF's built-in font covers Latin-1 only: common symbols become their plain form ("••1234" →
    "**1234") and any other character "?". The Excel file keeps every character."""
    return text.translate(_PLAIN).encode("latin-1", "replace").decode("latin-1")


class _Report(FPDF):
    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Helvetica", size=7)
        self.cell(0, 6, f"Page {self.page_no()} of {{nb}}", align="R")


def _pdf(filters: list[tuple[str, str]], summary: Summary, rows: list[Row]) -> bytes:
    pdf = _Report(orientation="landscape", format="A4")
    pdf.set_title(TITLE)
    pdf.set_margins(10, 10)
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    def line(text: str) -> None:
        pdf.cell(0, 5, _latin(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_font("Helvetica", style="B", size=13)
    pdf.cell(0, 8, TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", size=9)
    for label, value in filters:
        line(f"{label}: {value}")
    line(
        f"Transactions: {summary.transactions}   Money in: {_inr(summary.money_in)}"
        f"   Money out: {_inr(summary.money_out)}   Net: {_inr(summary.net)}   (amounts in INR)"
    )
    pdf.ln(3)

    pdf.set_font("Helvetica", size=8)
    align = ("LEFT",) * (len(COLUMNS) - 1) + ("RIGHT",)
    with pdf.table(col_widths=_PDF_WIDTHS, text_align=align, line_height=4.5) as table:
        table.row(COLUMNS)
        for r in rows:
            cells = (_day(r.txn.occurred_on), *_texts(r), _inr(r.txn.amount))
            table.row([_latin(cell) for cell in cells])
    return bytes(pdf.output())
