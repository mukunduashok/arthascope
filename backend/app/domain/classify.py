"""Classify funds and ETFs from their names, where statements don't say (or say it wrongly)."""

import re

from app.db.enums import AssetClass, InstrumentKind

_DEBT_WORDS = (
    "LIQUID",
    "GILT",
    "G-SEC",
    "G- SEC",
    "BOND",
    "SDL",
    "DEBT",
    "MONEY MARKET",
    "OVERNIGHT",
    "TREASURY",
)
_CAS_TYPES = {"EQUITY": AssetClass.EQUITY, "DEBT": AssetClass.DEBT, "HYBRID": AssetClass.HYBRID}


def fund(name: str, cas_type: str | None = None) -> tuple[InstrumentKind, AssetClass]:
    """Kind (mutual fund / ETF) and asset class of a fund. Gold / silver / debt words in the name win
    over the statement's type; ETFs default to equity."""
    upper = name.upper()
    is_fof = "FOF" in upper or "FUND OF FUND" in upper
    kind = (
        InstrumentKind.ETF
        if ("ETF" in upper or "BEES" in upper or "EXCHANGE" in upper) and not is_fof
        else InstrumentKind.MUTUAL_FUND
    )
    if "GOLD" in upper:
        return kind, AssetClass.GOLD
    if "SILVER" in upper:
        return kind, AssetClass.ALTERNATIVE
    if any(w in upper for w in _DEBT_WORDS):
        return kind, AssetClass.DEBT
    stated = _CAS_TYPES.get((cas_type or "").upper())
    if stated is not None:
        return kind, stated
    return kind, AssetClass.EQUITY if kind == InstrumentKind.ETF or "INDEX" in upper else AssetClass.OTHER


def equity_kind(isin: str, name: str) -> tuple[InstrumentKind, AssetClass]:
    """Kind and asset class of an exchange-listed holding (a demat statement or broker export line)."""
    if not isin.startswith("INF"):
        upper = name.upper()
        if isin[7:9] == "07":  # debentures: a CDSL CAS lists NCDs among the equities
            return InstrumentKind.BOND, AssetClass.DEBT
        if re.search(r"\bREIT\b|REAL ESTATE INVESTMENT TRUST", upper):
            return InstrumentKind.REIT, AssetClass.REAL_ESTATE
        if re.search(r"\bINVIT\b|INFRASTRUCTURE INVESTMENT TR", upper):
            return InstrumentKind.INVIT, AssetClass.ALTERNATIVE
        return InstrumentKind.STOCK, AssetClass.EQUITY
    _, asset_class = fund(name)
    return InstrumentKind.ETF, asset_class


def isin_kind(isin: str) -> tuple[InstrumentKind, AssetClass]:
    """Indian ISINs: characters 8-9 are the security type ("01" = equity shares)."""
    if isin.startswith("INF"):
        return InstrumentKind.ETF, AssetClass.EQUITY
    if isin[7:9] == "01":
        return InstrumentKind.STOCK, AssetClass.EQUITY
    if isin.startswith("IN0"):
        return InstrumentKind.GOVERNMENT_SECURITY, AssetClass.DEBT
    return InstrumentKind.BOND, AssetClass.DEBT


def bond_kind(isin: str, name: str) -> tuple[InstrumentKind, AssetClass]:
    upper = name.upper()
    if "SGB" in upper or "SOVEREIGN GOLD" in upper:
        return InstrumentKind.SGB, AssetClass.GOLD
    if isin.startswith("IN0"):
        return InstrumentKind.GOVERNMENT_SECURITY, AssetClass.DEBT
    return InstrumentKind.BOND, AssetClass.DEBT


def plan(name: str) -> str:
    return "direct" if "direct" in name.lower() else "regular"


def option(name: str) -> str:
    lowered = name.lower()
    return "idcw" if any(w in lowered for w in ("idcw", "dividend", "payout")) else "growth"
