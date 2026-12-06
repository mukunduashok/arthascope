"""Daily market prices from free public sources, matched to our instruments by ISIN.

- AMFI NAVAll.txt: every mutual fund NAV (one file, updated each evening).
- NSE bhavcopy (UDiFF CSV): closing price of every listed security (stocks, ETFs, bonds, SGBs).
"""

import csv
import io
import logging
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.base import Source
from app.db.enums import InstrumentKind
from app.db.models import Instrument, Price

log = logging.getLogger(__name__)

AMFI_URL = "https://portal.amfiindia.com/spages/NAVAll.txt"
NSE_URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
_HEADERS = {"User-Agent": "Mozilla/5.0 (arthascope personal finance)", "Accept": "*/*"}
_TIMEOUT = 60
NSE_LOOKBACK_DAYS = 7  # weekends and holidays have no file

# Bonds / G-secs are left out on purpose: they trade rarely and some quotes are per 100 of face value,
# so they are valued at book value (statement value minus principal repaid) instead.
LISTED_KINDS = {
    InstrumentKind.STOCK,
    InstrumentKind.ETF,
    InstrumentKind.SGB,
    InstrumentKind.REIT,
    InstrumentKind.INVIT,
}

FUND_KINDS = {InstrumentKind.MUTUAL_FUND, InstrumentKind.ETF}

type Quotes = dict[str, tuple[date, Decimal]]  # ISIN -> (price date, price)
type Names = dict[str, str]  # ISIN -> official scheme name


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers=_HEADERS)  # noqa: S310 - fixed https URLs
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as resp:  # noqa: S310
        data: bytes = resp.read()
        return data


def parse_amfi(text: str) -> tuple[Quotes, Names]:
    """'code;ISIN growth/payout;ISIN reinvest;name;NAV;date' rows; other lines are section headers."""
    quotes: Quotes = {}
    names: Names = {}
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(";")]
        if len(parts) < 6 or not parts[0].isdigit():
            continue
        try:
            nav = Decimal(parts[-2])
            on = datetime.strptime(parts[-1], "%d-%b-%Y").date()
        except InvalidOperation, ValueError:
            continue  # "N.A." NAVs
        for isin in parts[1:3]:
            if isin.startswith("IN") and len(isin) == 12:
                quotes[isin] = (on, nav)
                names[isin] = parts[3]
    return quotes, names


def parse_nse(zipped: bytes) -> Quotes:
    quotes: Quotes = {}
    with zipfile.ZipFile(io.BytesIO(zipped)) as z, z.open(z.namelist()[0]) as f:
        for row in csv.DictReader(io.TextIOWrapper(f, "utf-8")):
            try:
                on = date.fromisoformat(row["TradDt"])
                price = Decimal(row["ClsPric"])
            except InvalidOperation, ValueError, KeyError:
                continue
            isin = row.get("ISIN", "")
            # The same ISIN can trade in several series; prefer the regular equity series.
            if isin and (isin not in quotes or row.get("SctySrs") == "EQ"):
                quotes[isin] = (on, price)
    return quotes


def fetch_amfi(session: Session) -> Quotes:
    """NAVs; also replaces raw statement names of our funds with AMFI's official scheme names."""
    quotes, names = parse_amfi(_get(AMFI_URL).decode("utf-8", errors="replace"))
    for inst in session.scalars(
        select(Instrument).where(Instrument.kind.in_(FUND_KINDS), Instrument.isin.in_(names))
    ):
        if inst.isin and inst.name != names[inst.isin]:
            inst.name = names[inst.isin]
    return quotes


def fetch_nse(today: date) -> Quotes:
    for back in range(NSE_LOOKBACK_DAYS):
        day = today - timedelta(days=back)
        try:
            return parse_nse(_get(NSE_URL.format(day=day)))
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
    log.warning("No NSE bhavcopy found in the last %d days", NSE_LOOKBACK_DAYS)
    return {}


def store_quotes(session: Session, quotes: Quotes, kinds: set[InstrumentKind]) -> int:
    """Insert prices for our instruments of the given kinds. Returns how many were stored."""
    if not quotes:
        return 0
    wanted = session.execute(
        select(Instrument.id, Instrument.isin).where(Instrument.kind.in_(kinds), Instrument.isin.in_(quotes))
    ).all()
    rows = [
        {"instrument_id": iid, "price_date": quotes[isin][0], "price": quotes[isin][1], "source": Source.API}
        for iid, isin in wanted
        if isin
    ]
    if rows:
        session.execute(insert(Price).values(rows).on_conflict_do_nothing())
    return len(rows)


def update_prices(session: Session, today: date) -> dict[str, int]:
    """Fetch and store the latest prices. Each source fails independently (-1 = failed)."""
    sources: list[tuple[str, Callable[[], Quotes], set[InstrumentKind]]] = [
        ("amfi", lambda: fetch_amfi(session), {InstrumentKind.MUTUAL_FUND}),
        ("nse", lambda: fetch_nse(today), LISTED_KINDS),
    ]
    stats: dict[str, int] = {}
    for name, fetch, kinds in sources:
        try:
            stats[name] = store_quotes(session, fetch(), kinds)
            session.commit()
        except Exception:
            session.rollback()
            log.exception("Price update from %s failed", name)
            stats[name] = -1
    log.info("Prices updated: %s", stats)
    return stats
