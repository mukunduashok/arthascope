"""CAMS / KFintech CAS: mutual fund folios with their full transaction history.

`read_mf` turns casparser's output into plain dataclasses (no database); `store_mf` writes them.
"""

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from casparser.types import CASData, Scheme, TransactionType

from app.db.enums import AccountKind, InstitutionKind, InvestmentTxnKind
from app.domain import classify, reconcile, resolve
from app.domain.holdings import dedupe_keys, insert_transactions, record_holding
from app.parsers.base import ParseContext, source_of
from app.parsers.text import day, required_day

log = logging.getLogger(__name__)

_TXN_KIND = {
    TransactionType.PURCHASE: InvestmentTxnKind.BUY,
    TransactionType.PURCHASE_SIP: InvestmentTxnKind.SIP,
    TransactionType.REDEMPTION: InvestmentTxnKind.SELL,
    TransactionType.SWITCH_IN: InvestmentTxnKind.SWITCH_IN,
    TransactionType.SWITCH_IN_MERGER: InvestmentTxnKind.MERGER_IN,
    TransactionType.SWITCH_OUT: InvestmentTxnKind.SWITCH_OUT,
    TransactionType.SWITCH_OUT_MERGER: InvestmentTxnKind.MERGER_OUT,
    TransactionType.DIVIDEND_PAYOUT: InvestmentTxnKind.DIVIDEND_PAYOUT,
    TransactionType.DIVIDEND_REINVEST: InvestmentTxnKind.DIVIDEND_REINVEST,
    TransactionType.STT_TAX: InvestmentTxnKind.TAX,
    TransactionType.STAMP_DUTY_TAX: InvestmentTxnKind.TAX,
    TransactionType.TDS_TAX: InvestmentTxnKind.TAX,
    TransactionType.GIFT_IN: InvestmentTxnKind.GIFT_IN,
    TransactionType.GIFT_OUT: InvestmentTxnKind.GIFT_OUT,
    TransactionType.REVERSAL: InvestmentTxnKind.REVERSAL,
}
# Cash leaves you for these, arrives for those; amounts are stored as cash flow to you (XIRR-ready).
_OUTFLOW = {
    InvestmentTxnKind.BUY,
    InvestmentTxnKind.SIP,
    InvestmentTxnKind.SWITCH_IN,
    InvestmentTxnKind.MERGER_IN,
    InvestmentTxnKind.TAX,
}
_INFLOW = {
    InvestmentTxnKind.SELL,
    InvestmentTxnKind.SWITCH_OUT,
    InvestmentTxnKind.MERGER_OUT,
    InvestmentTxnKind.DIVIDEND_PAYOUT,
}
_NO_CASH = {InvestmentTxnKind.DIVIDEND_REINVEST, InvestmentTxnKind.GIFT_IN, InvestmentTxnKind.GIFT_OUT}


@dataclass(frozen=True, slots=True)
class MfTxn:
    on: date
    type_word: str  # casparser's transaction type, e.g. "PURCHASE_SIP"
    kind: InvestmentTxnKind
    units: Decimal | None
    nav: Decimal | None
    amount: Decimal | None  # as printed: purchases positive
    balance: Decimal | None
    description: str


@dataclass(frozen=True, slots=True)
class MfScheme:
    name: str
    cas_type: str | None
    isin: str | None
    amfi: str | None
    units_mismatch: bool  # printed closing units differ from the computed ones
    as_of: date
    units: Decimal | None
    nav: Decimal | None
    value: Decimal
    cost: Decimal | None
    transactions: list[MfTxn]


@dataclass(frozen=True, slots=True)
class MfFolio:
    pan: str | None
    holder: str | None
    amc: str
    folio: str  # whitespace-free, upper case
    schemes: list[MfScheme]


@dataclass(frozen=True, slots=True)
class MfStatement:
    to: date | None  # statement period end
    folios: list[MfFolio]


def norm_folio(folio: str) -> str:
    return "".join(folio.split()).upper()


def read_mf(data: CASData) -> MfStatement:
    return MfStatement(
        to=day(data.statement_period.to),
        folios=[
            MfFolio(
                pan=folio.PAN,
                holder=folio.name or data.investor_info.name,
                amc=folio.amc,
                folio=norm_folio(folio.folio),
                schemes=[_scheme(s) for s in folio.schemes],
            )
            for folio in data.folios
        ],
    )


def _scheme(scheme: Scheme) -> MfScheme:
    val = scheme.valuation
    return MfScheme(
        name=scheme.scheme,
        cas_type=scheme.type,
        isin=scheme.isin,
        amfi=scheme.amfi,
        units_mismatch=scheme.close != scheme.close_calculated,
        as_of=required_day(val.date),
        units=scheme.close,
        nav=val.nav,
        value=val.value,
        cost=val.cost,
        transactions=[
            MfTxn(
                on=required_day(t.date),
                type_word=t.type.value,
                kind=_TXN_KIND.get(t.type, InvestmentTxnKind.OTHER),
                units=t.units,
                nav=t.nav,
                amount=t.amount,
                balance=t.balance,
                description=t.description,
            )
            for t in scheme.transactions
            if t.amount is not None or t.units is not None  # else a "***Cancelled***" marker row
        ],
    )


def store_mf(ctx: ParseContext, st: MfStatement) -> None:
    s = ctx.session
    mismatches = 0
    for folio in st.folios:
        owner = resolve.person_for_pan(s, ctx.cipher, folio.pan, folio.holder)
        amc = resolve.institution(s, folio.amc, InstitutionKind.AMC)
        acct = resolve.account(
            s,
            kind=AccountKind.MF_FOLIO,
            identifier=folio.folio,
            name=f"{amc.name} {folio.folio}",
            owner_id=owner.id if owner else None,
            institution_id=amc.id,
        )
        listed: set[int] = set()
        for scheme in folio.schemes:
            kind, asset_class = classify.fund(scheme.name, scheme.cas_type)
            inst = resolve.instrument(
                s,
                isin=scheme.isin,
                amfi_code=scheme.amfi,
                kind=kind,
                name=scheme.name.strip(),
                asset_class=asset_class,
                plan=classify.plan(scheme.name),
                option=classify.option(scheme.name),
                issuer_id=amc.id,
            )
            if inst is None:
                log.warning("Scheme without ISIN/AMFI code skipped")
                continue
            reconcile.reclassify(inst, kind, asset_class)
            listed.add(inst.id)
            mismatches += scheme.units_mismatch
            _store_transactions(ctx, acct.id, inst.id, folio.folio, scheme)
            record_holding(
                s,
                ctx.source_ref,
                account_id=acct.id,
                instrument_id=inst.id,
                as_of=scheme.as_of,
                units=scheme.units,
                price=scheme.nav,
                value=scheme.value,
                cost=scheme.cost,
            )
        if st.to is not None:
            reconcile.close_unlisted(s, ctx.source_ref, acct.id, st.to, listed)
    if mismatches:
        log.warning("CAS: %d scheme(s) where printed closing units != computed", mismatches)


def _store_transactions(
    ctx: ParseContext, account_id: int, instrument_id: int, folio: str, scheme: MfScheme
) -> None:
    scheme_id = scheme.isin or scheme.amfi
    keys = dedupe_keys(
        "cas",
        (
            f"{folio}|{scheme_id}|{t.on}|{t.type_word}|{t.units}|{t.amount}|{t.balance}"
            for t in scheme.transactions
        ),
    )
    insert_transactions(
        ctx.session,
        [
            {
                "account_id": account_id,
                "instrument_id": instrument_id,
                "trade_date": t.on,
                "kind": t.kind,
                "units": t.units,
                "price": t.nav,
                "amount": _cash_flow(t.kind, t.amount),
                "charges": Decimal(0),
                "description": t.description[:500],
                "details": {},
                "source": source_of(ctx.source_ref),
                "source_ref": ctx.source_ref,
                "dedupe_key": key,
            }
            for t, key in zip(scheme.transactions, keys, strict=True)
        ],
    )


def _cash_flow(kind: InvestmentTxnKind, amount: Decimal | None) -> Decimal:
    if amount is None or kind in _NO_CASH:
        return Decimal(0)
    if kind in _OUTFLOW:
        return -abs(amount)
    if kind in _INFLOW:
        return abs(amount)
    return -amount  # reversal/other: casparser prints purchases positive, so refunds come out positive
