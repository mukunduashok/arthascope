"""NPS transaction statements (KFintech CRA PDF): schemes, units, NAV and every contribution / charge.

Statements cover either the whole history or a period (e.g. financial-year-to-date monthly emails);
dedupe keys make overlapping imports a no-op. Two transaction layouts:
- fund rows: one row per scheme ("Name of Fund ... Units NAV Amount"); the scheme line may come before
  or after the numbers, so each "... PENSION FUND" line starts a block that must hold one of each;
- columns (2024-25): schemes side by side; each NAV's position under the "NAV" headers gives the scheme.
Checks before anything is stored: holdings add up to the printed total; and either opening units plus
the transactions' units equal each scheme's holding, or every row satisfies units x NAV = amount.
"""

import itertools
import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import AccountKind, AssetClass, InstitutionKind, InstrumentKind, InvestmentTxnKind
from app.db.models import Instrument
from app.domain import resolve
from app.domain.holdings import dedupe_keys, insert_prices, insert_transactions, record_holding
from app.ingest.message import FetchedEmail
from app.parsers import pdf as pdf_reader
from app.parsers.base import ParseContext, source_of
from app.parsers.text import day, number, required_day

log = logging.getLogger(__name__)

VERSION = "3"  # 2: period statements (row checks), whitespace-tolerant. 3: 2024-26 period layouts

_CRA = "KFINTECH CRA (NPS)"
_ROUNDING = Decimal("0.05")
_PRAN_RE = re.compile(r"\bPRAN\s+(\d{12})\b")
_TIER_RE = re.compile(r"Transaction Statement - Tier (I{1,2})\b")
_AS_ON_RE = re.compile(r"Investment Details as on (\d{2}-\d{2}-\d{4})")
_PERIOD_TIER_RE = re.compile(r"\bSCHEME [A-Z] - TIER (I{1,2})\b")
_AS_OF_RE = re.compile(r"\bas of ([A-Z][a-z]{2} \d{1,2}, ?\d{4})")
_SCHEME_RE = re.compile(r"\bSCHEME ([A-Z]) - TIER (I{1,2})\b")
_HOLDING_NUMS_RE = re.compile(r"([\d,]+\.\d{4})\s+([\d,]+\.\d{4})\s+([\d,]+\.\d{2})\b")
_TOTAL_VALUE_RE = re.compile(r"^\s*Total\s+([\d,]+\.\d{2})\s*$")
_TXN_START_RE = re.compile(r"^\s*(\d{2}-[A-Z][a-z]{2}-\d{2}(?:\d{2})?)\s+(\w+)(.*)$")
_AMOUNT_ROW_RE = re.compile(r"(\(?[\d,]+\.\d{4}\)?)\s+([\d,]+\.\d{4})\s+(\(?[\d,]+\.\d{2}\)?)\s*$")
_FUND_NAME_RE = re.compile(r"[A-Z][A-Z&./-]+(?:\s+[A-Z&./-]+)*\s+PENSION FUND")
# Column layout: "(amount) (units)" pairs on the dated row, NAVs on a following line.
_AMOUNT_TOKEN_RE = re.compile(r"^\(?[\d,]+\.\d{2}\)?$")
_UNITS_TOKEN_RE = re.compile(r"^\(?[\d,]+\.\d{4}\)?$")
_NUMBER_TOKEN_RE = re.compile(r"^\(?[\d,]+\.\d+\)?$")
_NAV_LINE_RE = re.compile(r"^(?:\s*\d{4})?(?:\s+[\d,]+\.\d{4})+\s*$")
_PFM_RE = re.compile(r"A/C ([A-Z][A-Z .&]*?PENSION FUND)")
# Without "A/C": the fund manager is the capitalised words just before "PENSION FUND".
_PFM_PLAIN_RE = re.compile(r"\b((?:(?!(?i:NPS|TRUST|A/C|SCHEME)\b)[A-Z][A-Z&.]*\s){1,3}PENSION FUND)\b")

# Scheme letter -> asset class (E equity, C corporate debt, G government securities, A alternatives).
_ASSET_CLASS = {
    "E": AssetClass.EQUITY,
    "C": AssetClass.DEBT,
    "G": AssetClass.DEBT,
    "A": AssetClass.ALTERNATIVE,
}
_TXN_KIND = {"Contribution": InvestmentTxnKind.CONTRIBUTION, "Billing": InvestmentTxnKind.CHARGE}


@dataclass(frozen=True, slots=True)
class NpsTxn:
    on: date
    type_word: str  # "Contribution", "Billing", "Scheme" (change), ...
    particulars: str
    scheme: str  # "E", "C", "G", "A"
    units: Decimal
    nav: Decimal
    amount: Decimal  # as printed; negative when shown in parentheses


@dataclass(frozen=True, slots=True)
class NpsHolding:
    scheme: str
    units: Decimal
    nav: Decimal
    value: Decimal


@dataclass(slots=True)
class NpsStatement:
    pran: str
    tier: str  # "I" or "II"
    pfm: str  # pension fund manager, e.g. "HDFC PENSION FUND"
    as_of: date
    holdings: list[NpsHolding] = field(default_factory=list)
    transactions: list[NpsTxn] = field(default_factory=list)
    opening_units: dict[str, Decimal] = field(default_factory=dict)  # scheme -> units, when printed


class NpsStatementError(ValueError):
    """The statement could not be read, or its numbers don't reconcile."""


def parse(email: FetchedEmail, ctx: ParseContext) -> bool:
    pdfs = [
        a.content
        for a in email.attachments
        if a.filename.lower().endswith(".pdf") or a.content[:5] == b"%PDF-"
    ]
    found = False
    for pdf in pdfs:
        pages = _layout_pages(pdf, ctx.passwords)
        if not pages or not re.search(r"NATIONAL\s+PENSION\s+SYSTEM", pages[0]):
            continue
        store_statement(ctx, read_statement(pages))
        found = True
    return found


def _layout_pages(pdf: bytes, passwords: list[str]) -> list[str]:
    return pdf_reader.layout_pages(pdf, passwords).pages


def read_statement(pages: list[str]) -> NpsStatement:
    # Layout text pads words with runs of spaces; collapse them so the patterns stay simple.
    text = "\n".join(" ".join(line.split()) for page in pages for line in page.splitlines())
    statement = _header(text)

    # Holdings ("Investment Details") come first and end with the printed total.
    lines = text.splitlines()
    total = next(((i, m) for i, ln in enumerate(lines) if (m := _TOTAL_VALUE_RE.match(ln))), None)
    if total is None:
        raise NpsStatementError("NPS holdings total not found")
    total_at, printed_total = total[0], number(total[1].group(1))
    statement.holdings = _holdings(lines[:total_at])
    if not statement.holdings or printed_total != sum(h.value for h in statement.holdings):
        raise NpsStatementError("NPS holdings do not add up to the printed total")

    raw = [ln.rstrip() for page in pages for ln in page.splitlines()]
    raw_total_at = next(i for i, ln in enumerate(raw) if _TOTAL_VALUE_RE.match(" ".join(ln.split())))
    details_at = next((i for i, ln in enumerate(lines) if ln == "Transaction Details"), None)
    if any(_is_nav_header(ln) for ln in raw[raw_total_at:]):
        statement.transactions, statement.opening_units = _column_txns(raw[raw_total_at + 1 :])
    elif details_at is not None:
        statement.transactions = _fund_row_txns(lines[details_at + 1 :])
    else:
        raise NpsStatementError("NPS statement has no transaction details")
    if not _units_reconcile(statement) and not _rows_consistent(statement):
        raise NpsStatementError("NPS transactions do not reconcile (units or units x NAV)")
    return statement


def _header(text: str) -> NpsStatement:
    pran = _PRAN_RE.search(text)
    tier = _TIER_RE.search(text) or _PERIOD_TIER_RE.search(text)
    pfm = _PFM_RE.search(text) or _PFM_PLAIN_RE.search(text)
    as_of: date | None = None
    if m := _AS_ON_RE.search(text):
        as_of = day(m.group(1))
    elif m := _AS_OF_RE.search(text):
        as_of = datetime.strptime(m.group(1).replace(", ", ","), "%b %d,%Y").date()
    if not (pran and tier and pfm and as_of):
        raise NpsStatementError("NPS statement header not recognised")
    return NpsStatement(pran.group(1), tier.group(1), " ".join(pfm.group(1).split()), as_of)


def _holdings(lines: list[str]) -> list[NpsHolding]:
    """'units NAV value' rows; the scheme is on the same line or within the next three."""
    out = []
    for i, ln in enumerate(lines):
        if not (m := _HOLDING_NUMS_RE.search(ln)):
            continue
        scheme = next((s.group(1) for nxt in lines[i : i + 4] if (s := _SCHEME_RE.search(nxt))), None)
        if scheme is None:
            raise NpsStatementError("NPS holding without a scheme")
        out.append(NpsHolding(scheme, number(m.group(1)), number(m.group(2)), number(m.group(3))))
    return out


def _fund_row_txns(lines: list[str]) -> list[NpsTxn]:
    """A dated line opens a transaction; each '... PENSION FUND' line opens a fund block that must hold
    exactly one scheme and one 'units NAV amount' row, in either order."""
    out: list[NpsTxn] = []
    current: tuple[date, str, str] | None = None
    block: dict[str, re.Match[str]] = {}

    def flush() -> None:
        if not block:
            return
        if current is None or len(block) != 2:
            raise NpsStatementError("NPS transaction row without a scheme or amount")
        on, type_word, particulars = current
        nums, scheme = block["nums"], block["scheme"]
        out.append(
            NpsTxn(
                on,
                type_word,
                particulars,
                scheme.group(1),
                number(nums.group(1)),
                number(nums.group(2)),
                number(nums.group(3)),
            )
        )
        block.clear()

    for ln in lines:
        if ln.strip().startswith("Note:"):
            break
        dated = _TXN_START_RE.match(ln)
        if dated or "PENSION FUND" in ln:
            flush()
        if dated:
            on = required_day(dated.group(1))
            current = (on, dated.group(2), _FUND_NAME_RE.split(dated.group(3))[0].strip())
        for key, pattern in (("scheme", _SCHEME_RE), ("nums", _AMOUNT_ROW_RE)):
            if m := pattern.search(ln):
                if key in block:
                    raise NpsStatementError("NPS fund block with two schemes or amounts")
                block[key] = m
    flush()
    return out


def _is_nav_header(line: str) -> bool:
    words = line.split()
    return len(words) >= 2 and set(words) == {"NAV"}


def _column_txns(raw: list[str]) -> tuple[list[NpsTxn], dict[str, Decimal]]:
    """Schemes side by side. The scheme header line gives their order; a NAV's position under the
    'NAV' headers gives its scheme, and the dated row's (amount, units) pairs follow the same order."""
    schemes: list[str] = []
    nav_cols: list[int] = []
    opening: dict[str, Decimal] = {}
    out: list[NpsTxn] = []
    current: tuple[date, str, str, list[tuple[Decimal, Decimal]]] | None = None

    for ln in raw:
        words = ln.split()
        if found := _SCHEME_RE.findall(ln):
            schemes = [code for code, _tier in found]
        elif _is_nav_header(ln):
            nav_cols = [m.start() for m in re.finditer(r"NAV", ln)]
        elif words[:2] == ["Opening", "Balance"]:
            opening_units = [number(w) for w in words[2:]]
            if len(opening_units) != len(schemes):
                raise NpsStatementError("NPS opening units do not match the schemes")
            opening = dict(zip(schemes, opening_units, strict=True))
        elif dated := _TXN_START_RE.match(ln):
            on = required_day(dated.group(1))
            text_words = [w for w in words[1:] if not _NUMBER_TOKEN_RE.match(w)]
            current = (on, "", " ".join(text_words), _pairs(words[1:]))
        elif current and _NAV_LINE_RE.match(ln):
            on, _, particulars, pairs = current
            navs = [(m.start(), number(m.group())) for m in re.finditer(r"[\d,]+\.\d{4}", ln)]
            if not nav_cols or len(navs) != len(pairs):
                raise NpsStatementError("NPS column row does not line up with its NAVs")
            for (col, nav), (amount, units) in zip(navs, pairs, strict=True):
                nearest = min(range(len(nav_cols)), key=lambda i: abs(nav_cols[i] - col))
                out.append(
                    NpsTxn(on, _column_type(particulars), particulars, schemes[nearest], units, nav, amount)
                )
            current = None
        elif current and words:
            # Wrapped particulars ("Contribution for Apr-", "2024").
            on, _, particulars, pairs = current
            current = (on, "", f"{particulars} {' '.join(words)}", pairs)
    return out, opening


def _pairs(words: list[str]) -> list[tuple[Decimal, Decimal]]:
    """Consecutive (amount, units) tokens; a lone amount (e.g. total charges) is skipped."""
    out = []
    for amount, units in itertools.pairwise(words):
        if _AMOUNT_TOKEN_RE.match(amount) and _UNITS_TOKEN_RE.match(units):
            out.append((number(amount), number(units)))
    return out


def _column_type(particulars: str) -> str:
    """Same type words as the fund-row layout, so overlapping statements dedupe."""
    if particulars.startswith("Billing"):
        return "Billing"
    if particulars.startswith("On account of"):
        return "Scheme"
    if "Contribution" in particulars:
        return "Contribution"
    return particulars.split()[0]


def _units_reconcile(statement: NpsStatement) -> bool:
    """Per scheme, opening units (zero for a whole-history statement) plus transaction units equal the
    holding."""
    units: defaultdict[str, Decimal] = defaultdict(Decimal, statement.opening_units)
    for t in statement.transactions:
        units[t.scheme] += t.units
    return all(units[h.scheme] == h.units for h in statement.holdings)


def _rows_consistent(statement: NpsStatement) -> bool:
    """Period statement: every row's units x NAV equals its amount (to rounding)."""
    return bool(statement.transactions) and all(
        abs(t.units * t.nav - t.amount) <= max(_ROUNDING, abs(t.amount) * Decimal("0.0005"))
        for t in statement.transactions
    )


# --- Import ------------------------------------------------------------------------------------


def store_statement(ctx: ParseContext, st: NpsStatement) -> None:
    s = ctx.session
    cra = resolve.institution(s, _CRA, InstitutionKind.OTHER)
    pfm = resolve.institution(s, st.pfm, InstitutionKind.PENSION_FUND)
    account = resolve.account(
        s,
        kind=AccountKind.NPS,
        identifier=f"{st.pran}-T{len(st.tier)}",
        name=f"NPS Tier {st.tier}",
        owner_id=None,
        institution_id=cra.id,
    )
    schemes = {h.scheme for h in st.holdings} | {t.scheme for t in st.transactions}
    instruments = {code: _scheme(s, st.pfm, code, st.tier, pfm.id) for code in sorted(schemes)}

    keys = dedupe_keys(
        "nps",
        (
            f"{st.pran}|{st.tier}|{t.on}|{t.type_word}|{t.scheme}|{t.units}|{t.amount}"
            for t in st.transactions
        ),
    )
    rows: list[dict[str, object]] = []
    for t, key in zip(st.transactions, keys, strict=True):
        kind, cash = _kind_and_cash(t)
        rows.append(
            {
                "account_id": account.id,
                "instrument_id": instruments[t.scheme].id,
                "trade_date": t.on,
                "kind": kind,
                "units": t.units,
                "price": t.nav,
                "amount": cash,
                "charges": -t.amount if kind == InvestmentTxnKind.CHARGE else Decimal(0),
                "description": f"{t.type_word} {t.particulars}".strip()[:500],
                "details": {"by": "employer"} if "Employer" in t.particulars else {},
                "source": source_of(ctx.source_ref),
                "source_ref": ctx.source_ref,
                "dedupe_key": key,
            }
        )
    insert_transactions(s, rows)

    for h in st.holdings:
        record_holding(
            s,
            ctx.source_ref,
            account_id=account.id,
            instrument_id=instruments[h.scheme].id,
            as_of=st.as_of,
            units=h.units,
            price=h.nav,
            value=h.value,
        )
    # The statement's own NAVs are stored first and win over a transaction's NAV on the same day.
    insert_prices(s, {(instruments[t.scheme].id, t.on): t.nav for t in st.transactions})


def _kind_and_cash(t: NpsTxn) -> tuple[InvestmentTxnKind, Decimal]:
    """Our sign: cash flow to you. Contributions are outflows; charges and rebalancing move no cash."""
    if t.type_word == "Scheme":
        return (InvestmentTxnKind.SWITCH_IN if t.units > 0 else InvestmentTxnKind.SWITCH_OUT), -t.amount
    kind = _TXN_KIND.get(t.type_word, InvestmentTxnKind.OTHER)
    if kind == InvestmentTxnKind.CONTRIBUTION:
        return kind, -abs(t.amount)
    if kind == InvestmentTxnKind.CHARGE:
        return kind, Decimal(0)
    return kind, -t.amount


def _scheme(s: Session, pfm_name: str, code: str, tier: str, pfm_id: int) -> Instrument:
    name = f"{pfm_name} SCHEME {code} - TIER {tier}"
    inst = s.scalar(
        select(Instrument).where(Instrument.kind == InstrumentKind.NPS_SCHEME, Instrument.name == name)
    )
    if inst is None:
        inst = Instrument(
            kind=InstrumentKind.NPS_SCHEME,
            name=name,
            asset_class=_ASSET_CLASS.get(code, AssetClass.OTHER),
            issuer_id=pfm_id,
            terms={"scheme": code, "tier": tier},
        )
        s.add(inst)
        s.flush()
    return inst
