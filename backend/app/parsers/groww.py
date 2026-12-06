"""Read Groww's four exports (xlsx) into the rows of `app.domain.groww.files`.

- Stocks order history ("Stock name, Symbol, ISIN, Type, Quantity, Value, ...")
- Stocks holdings statement ("Stock Name, ISIN, Quantity, Average buy price, ...")
- Mutual fund order history ("Scheme Name, Transaction Type, Units, NAV, Amount, Date")
- Mutual fund holdings statement ("Scheme Name, AMC, ..., Folio No., Source, Units, Invested Value, ...")

The kind is detected from the header row, so the user does not say which file it is. `read` touches no
database; `import_groww` reads a file and hands its rows to `app.domain.broker_import`.
"""

import io
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import openpyxl
from sqlalchemy.orm import Session

from app.domain import broker_import
from app.domain.groww.common import BrokerImportError
from app.domain.groww.files import (
    FileKind,
    FundHolding,
    FundOrder,
    GrowwFile,
    StockHolding,
    StockOrder,
)
from app.domain.groww.report import Report
from app.parsers.text import required_day


class UnsupportedFileError(ValueError):
    """Not a Groww export we can read."""


_MAX_UNPACKED_BYTES = 200 * 1024 * 1024
_STOCK_ORDER_HEADER = ("Stock name", "Symbol", "ISIN", "Type", "Quantity", "Value")
_STOCK_HOLDING_HEADER = ("Stock Name", "ISIN", "Quantity")
_FUND_ORDER_HEADER = ("Scheme Name", "Transaction Type", "Units", "NAV", "Amount", "Date")
_FUND_HOLDING_HEADER = ("Scheme Name", "AMC")
_SIDES = {"BUY": "BUY", "PURCHASE": "BUY", "SELL": "SELL", "REDEEM": "SELL", "REDEMPTION": "SELL"}


def import_groww(session: Session, content: bytes, expect: FileKind | None = None) -> Report:
    """Import one file. `expect` (what the user chose) refuses a file of another kind before importing."""
    try:
        f = read(content)
    except UnsupportedFileError as exc:
        raise BrokerImportError(str(exc)) from exc
    return broker_import.import_file(session, f, expect)


def _num(value: Any) -> Decimal:
    try:
        return Decimal(str(value).replace(",", "").strip())
    except InvalidOperation as exc:
        raise UnsupportedFileError(f"Not a number: {value!r}") from exc


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _find(rows: list[tuple[Any, ...]], header: tuple[str, ...]) -> int | None:
    for i, row in enumerate(rows):
        if tuple(_text(c) for c in row[: len(header)]) == header:
            return i
    return None


def _refuse_zip_bomb(content: bytes) -> None:
    """An xlsx is a zip; a tiny file can unpack to gigabytes. Check the sizes it declares first."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if sum(info.file_size for info in archive.infolist()) > _MAX_UNPACKED_BYTES:
            raise UnsupportedFileError("The file is too large once unpacked")


def read(content: bytes) -> GrowwFile:
    try:
        _refuse_zip_bomb(content)
        sheet = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True).active
        rows = [tuple(r) for r in sheet.iter_rows(values_only=True)] if sheet is not None else []
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise UnsupportedFileError("Not an xlsx file") from exc

    holder = next((_text(r[1]) for r in rows[:12] if _text(r[0]) == "Name" and r[1]), "")
    if not holder:
        raise UnsupportedFileError("No account holder in the file")
    empty: dict[str, list[Any]] = {
        "stock_orders": [],
        "stock_holdings": [],
        "fund_orders": [],
        "fund_holdings": [],
    }
    if (at := _find(rows, _STOCK_ORDER_HEADER)) is not None:
        return GrowwFile("stocks_orders", holder, None, **{**empty, "stock_orders": _stock_orders(rows, at)})
    if (at := _find(rows, _STOCK_HOLDING_HEADER)) is not None:
        return GrowwFile(
            "stocks_holdings",
            holder,
            _statement_date(rows),
            **{**empty, "stock_holdings": _stock_holdings(rows, at)},
        )
    if (at := _find(rows, _FUND_ORDER_HEADER)) is not None:
        return GrowwFile("mf_orders", holder, None, **{**empty, "fund_orders": _fund_orders(rows, at)})
    if (at := _find(rows, _FUND_HOLDING_HEADER)) is not None:
        return GrowwFile(
            "mf_holdings",
            holder,
            _statement_date(rows),
            **{**empty, "fund_holdings": _fund_holdings(rows, at)},
        )
    raise UnsupportedFileError("Not a Groww stocks/mutual fund holdings or order file")


def _statement_date(rows: list[tuple[Any, ...]]) -> date:
    for row in rows[:20]:
        match = re.search(r"as on (\d{2}-\d{2}-\d{4}|\d{4}-\d{2}-\d{2})", _text(row[0]), re.IGNORECASE)
        if match:
            return required_day(match.group(1))
    raise UnsupportedFileError("No statement date in the file")


def _columns(header: tuple[Any, ...]) -> dict[str, int]:
    return {_text(name): i for i, name in enumerate(header) if name}


def _stock_orders(rows: list[tuple[Any, ...]], at: int) -> list[StockOrder]:
    col = _columns(rows[at])
    orders = []
    for r in rows[at + 1 :]:
        side = _SIDES.get(_text(r[col["Type"]]).upper())
        if not _text(r[col["ISIN"]]) or side is None:
            continue
        if _text(r[col["Order status"]]).lower() != "executed":
            continue
        executed = datetime.strptime(_text(r[col["Execution date and time"]]), "%d-%m-%Y %I:%M %p")
        isin = _text(r[col["ISIN"]])
        orders.append(
            StockOrder(
                name=_text(r[col["Stock name"]]) or _text(r[col["Symbol"]]) or isin,
                isin=isin,
                side="BUY" if side == "BUY" else "SELL",
                units=_num(r[col["Quantity"]]),
                value=_num(r[col["Value"]]),
                day=executed.date(),
                ref=f"{_text(r[col['Exchange Order Id']])}|{executed:%Y%m%d%H%M}",
            )
        )
    return orders


def _stock_holdings(rows: list[tuple[Any, ...]], at: int) -> list[StockHolding]:
    col = _columns(rows[at])
    return [
        StockHolding(
            name=_text(r[col["Stock Name"]]),
            isin=_text(r[col["ISIN"]]),
            units=_num(r[col["Quantity"]]),
            invested=_num(r[col["Buy value"]]),
            price=_num(r[col["Closing price"]]),
            value=_num(r[col["Closing value"]]),
        )
        for r in rows[at + 1 :]
        if _text(r[col["ISIN"]]).startswith("IN")
    ]


def _fund_orders(rows: list[tuple[Any, ...]], at: int) -> list[FundOrder]:
    col = _columns(rows[at])
    orders = []
    for r in rows[at + 1 :]:
        side = _SIDES.get(_text(r[col["Transaction Type"]]).upper())
        if not _text(r[col["Scheme Name"]]) or side is None:
            continue
        orders.append(
            FundOrder(
                name=_text(r[col["Scheme Name"]]),
                side="BUY" if side == "BUY" else "SELL",
                units=_num(r[col["Units"]]),
                nav=_num(r[col["NAV"]]),
                amount=_num(r[col["Amount"]]),
                day=datetime.strptime(_text(r[col["Date"]]), "%d %b %Y").date(),
            )
        )
    return orders


def _fund_holdings(rows: list[tuple[Any, ...]], at: int) -> list[FundHolding]:
    col = _columns(rows[at])
    return [
        FundHolding(
            name=_text(r[col["Scheme Name"]]),
            amc=_text(r[col["AMC"]]),
            folio=_text(r[col["Folio No."]]),
            units=_num(r[col["Units"]]),
            invested=_num(r[col["Invested Value"]]),
            value=_num(r[col["Current Value"]]),
        )
        for r in rows[at + 1 :]
        if _text(r[col["Scheme Name"]]) and _text(r[col["Folio No."]])
    ]
