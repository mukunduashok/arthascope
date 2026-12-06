"""NSDL accounts inside a CDSL CAS.

casparser (1.4.1) skips the "NSDL Demat Accounts" section of a CDSL CAS (e.g. Wint bonds). We read the
holding rows from the layout text and accept them only if they add up to the printed section total.
"""

import logging
import re
from dataclasses import dataclass
from decimal import Decimal

from app.db.enums import AccountKind, InstitutionKind
from app.domain import classify, reconcile, resolve
from app.domain.holdings import record_holding
from app.parsers.base import ParseContext
from app.parsers.cas_demat import DematStatement, owner_id
from app.parsers.text import number

log = logging.getLogger(__name__)

_NSDL_TOTAL_RE = re.compile(r"NSDL Demat Accounts?\s+([\d,]+\.\d{2})")
_PORTFOLIO_VALUE_RE = re.compile(r"Portfolio Value\s*`?\s*([\d,]+\.\d{2})")
_NSDL_DP_RE = re.compile(r"DP Name\s*:\s*(.+?)\s+DP ID\s*:\s*(IN\d{6})\s+CLIENT ID\s*:\s*(\d{8})")
# ISIN, (name fragments), quantity, price, value
_HOLDING_RE = re.compile(
    r"^\s*(IN[A-Z0-9]{10})\b.*?\s(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+([\d,]+\.\d{2})\s*$"
)


@dataclass(frozen=True, slots=True)
class NsdlHolding:
    isin: str
    units: Decimal
    price: Decimal
    value: Decimal


@dataclass(frozen=True, slots=True)
class NsdlSection:
    dp_name: str
    dp_id: str
    client_id: str
    holdings: list[NsdlHolding]


def read_nsdl_section(pages: list[str]) -> NsdlSection | None:
    """Holdings of the single NSDL account in a CDSL CAS, or None if absent or not verifiable."""
    text = "\n".join(pages)
    total_match = _NSDL_TOTAL_RE.search(text)
    if total_match is None:
        return None
    total = number(total_match.group(1))
    dps = {m.groups() for m in _NSDL_DP_RE.finditer(text)}
    if total == 0 or len(dps) != 1:
        log.warning("CAS: NSDL section skipped (%d NSDL accounts found)", len(dps))
        return None
    lines = text.splitlines()
    values = [
        (i, number(m.group(1))) for i, line in enumerate(lines) if (m := _PORTFOLIO_VALUE_RE.search(line))
    ]
    end = next((i for i, v in values if v == total), None)
    if end is None:
        log.warning("CAS: NSDL section skipped (section end not found)")
        return None
    start = max((i for i, _ in values if i < end), default=0)
    holdings = [
        NsdlHolding(m.group(1), Decimal(m.group(2)), Decimal(m.group(3)), number(m.group(4)))
        for line in lines[start:end]
        if (m := _HOLDING_RE.match(line))
    ]
    if sum(h.value for h in holdings) != total:
        log.warning("CAS: NSDL section skipped (rows do not add up to the printed total)")
        return None
    dp_name, dp_id, client_id = dps.pop()
    return NsdlSection(" ".join(dp_name.split()), dp_id, client_id, holdings)


def store_nsdl_section(ctx: ParseContext, section: NsdlSection, statement: DematStatement) -> None:
    s = ctx.session
    dp = resolve.institution(s, section.dp_name, InstitutionKind.BROKER)
    acct = resolve.account(
        s,
        kind=AccountKind.DEMAT,
        identifier=f"{section.dp_id}{section.client_id}",
        name=f"{dp.name} demat",
        owner_id=owner_id(ctx, statement.holder),
        institution_id=dp.id,
    )
    listed: set[int] = set()
    for h in section.holdings:
        kind, asset_class = classify.isin_kind(h.isin)
        # Names are not reliably on one line here; ISIN is a placeholder until another source names it.
        inst = resolve.instrument(
            s, isin=h.isin, amfi_code=None, kind=kind, name=h.isin, asset_class=asset_class
        )
        if inst is None:
            continue
        listed.add(inst.id)
        record_holding(
            s,
            ctx.source_ref,
            account_id=acct.id,
            instrument_id=inst.id,
            as_of=statement.as_of,
            units=h.units,
            price=h.price or None,
            value=h.value,
        )
    reconcile.close_unlisted(s, ctx.source_ref, acct.id, statement.as_of, listed)
