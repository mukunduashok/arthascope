"""The rows of Groww's four exports, as read by `app.parsers.groww` (which owns the file formats).

- Stocks order history, stocks holdings statement
- Mutual fund order history, mutual fund holdings statement (no ISIN: funds are matched by name, and folios
  by number without the "/xx" check suffix)
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

type FileKind = Literal["stocks_orders", "stocks_holdings", "mf_orders", "mf_holdings"]
type Side = Literal["BUY", "SELL"]


def sign(side: Side) -> int:
    """+1 for units bought, -1 for units sold."""
    return 1 if side == "BUY" else -1


@dataclass(frozen=True, slots=True)
class StockOrder:
    name: str
    isin: str
    side: Side
    units: Decimal
    value: Decimal
    day: date
    ref: str  # exchange order id + time: makes the order unique


@dataclass(frozen=True, slots=True)
class StockHolding:
    name: str
    isin: str
    units: Decimal
    invested: Decimal
    price: Decimal
    value: Decimal


@dataclass(frozen=True, slots=True)
class FundOrder:
    name: str
    side: Side
    units: Decimal
    nav: Decimal
    amount: Decimal
    day: date


@dataclass(frozen=True, slots=True)
class FundHolding:
    name: str
    amc: str
    folio: str
    units: Decimal
    invested: Decimal
    value: Decimal


@dataclass(frozen=True, slots=True)
class GrowwFile:
    kind: FileKind
    holder: str
    as_of: date | None  # holdings statements only
    stock_orders: list[StockOrder]
    stock_holdings: list[StockHolding]
    fund_orders: list[FundOrder]
    fund_holdings: list[FundHolding]
