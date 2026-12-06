"""CDSL / NSDL CAS: demat holdings (equities, bonds, funds) and the non-demat folios of the same investor.

`read_demat` turns casparser's output into plain dataclasses (no database); `store_demat` writes them.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from casparser.types import MutualFund, NSDLCASData
from sqlalchemy.orm import Session

from app.db.enums import AccountKind, InstitutionKind, InstrumentKind
from app.db.models import Instrument
from app.domain import classify, reconcile, resolve
from app.domain.holdings import record_holding
from app.parsers.base import ParseContext
from app.parsers.cas_mf import norm_folio
from app.parsers.text import day, required_day


@dataclass(frozen=True, slots=True)
class Valued:
    """What a statement says about one holding."""

    units: Decimal | None
    price: Decimal | None
    value: Decimal
    cost: Decimal | None = None
    quoted: bool = True  # the price is a market quote (not that of a redeemed, zero-value line)


@dataclass(frozen=True, slots=True)
class DematEquity:
    isin: str
    name: str
    nse_symbol: str | None
    held: Valued


@dataclass(frozen=True, slots=True)
class DematBond:
    isin: str
    name: str
    maturity: date | None
    terms: dict[str, str]  # coupon rate / frequency, face value; what the statement prints
    held: Valued


@dataclass(frozen=True, slots=True)
class DematFund:
    name: str
    cas_type: str | None
    isin: str | None
    amfi: str | None
    folio: str | None  # normalised; only on the "Mutual Fund Folios" section
    held: Valued


@dataclass(frozen=True, slots=True)
class Holder:
    pan: str | None
    name: str | None


@dataclass(frozen=True, slots=True)
class DematAccount:
    name: str  # the depository participant, or the "Mutual Fund Folios" section
    dp_id: str | None  # None for the section of non-demat folios
    identifier: str  # DP id + client id
    holder: Holder | None
    equities: list[DematEquity]
    bonds: list[DematBond]
    funds: list[DematFund]


@dataclass(frozen=True, slots=True)
class DematStatement:
    as_of: date
    accounts: list[DematAccount]

    @property
    def holder(self) -> Holder | None:
        return next((a.holder for a in self.accounts if a.holder), None)


def read_demat(data: NSDLCASData) -> DematStatement:
    return DematStatement(
        as_of=required_day(data.statement_period.to),
        accounts=[
            DematAccount(
                name=demat.name,
                dp_id=demat.dp_id,
                identifier=f"{demat.dp_id}{demat.client_id or ''}".replace(" ", ""),
                holder=Holder(demat.owners[0].PAN, demat.owners[0].name) if demat.owners else None,
                equities=[
                    DematEquity(
                        isin=eq.isin,
                        name=eq.name or "",
                        nse_symbol=eq.symbol if (eq.exchange or "").upper() == "NSE" else None,
                        held=Valued(
                            _printed_units(eq.num_shares, eq.price, eq.value),
                            eq.price,
                            eq.value,
                            quoted=bool(eq.value),
                        ),
                    )
                    for eq in demat.equities
                ],
                bonds=[
                    DematBond(
                        isin=bond.isin,
                        name=bond.name or "",
                        maturity=day(bond.maturity_date),
                        terms={
                            k: str(v)
                            for k, v in {
                                "coupon_rate": bond.coupon_rate,
                                "coupon_frequency": bond.coupon_frequency,
                                "face_value": bond.face_value,
                            }.items()
                            if v is not None
                        },
                        held=Valued(bond.num_bonds, bond.market_price, bond.value),
                    )
                    for bond in demat.bonds
                ],
                funds=[_fund(mf) for mf in demat.mutual_funds],
            )
            for demat in data.accounts
        ],
    )


def _fund(mf: MutualFund) -> DematFund:
    return DematFund(
        name=mf.name or "",
        cas_type=mf.type,
        isin=mf.isin,
        amfi=mf.amfi,
        folio=norm_folio(mf.folio) if mf.folio else None,
        held=Valued(mf.balance, mf.nav, mf.value, mf.total_cost),
    )


def _printed_units(units: Decimal, price: Decimal | None, value: Decimal) -> Decimal:
    """Units of a demat row. casparser can read a number from the security's name (an NCD's coupon) as the
    quantity, so check it against the printed value: zero value means nothing is held any more."""
    if value == 0:
        return Decimal(0)
    if price and abs(units * price - value) > max(Decimal(1), value / 100):
        implied = value / price
        whole = implied.quantize(Decimal(1))
        return whole if abs(implied - whole) < Decimal("0.01") else implied.quantize(Decimal("0.00000001"))
    return units


def owner_id(ctx: ParseContext, holder: Holder | None) -> int | None:
    owner = resolve.person_for_pan(
        ctx.session, ctx.cipher, holder.pan if holder else None, holder.name if holder else None
    )
    return owner.id if owner else None


def store_demat(ctx: ParseContext, st: DematStatement) -> None:
    s = ctx.session
    for demat in st.accounts:
        owner = owner_id(ctx, demat.holder)
        if not demat.dp_id:
            # "Mutual Fund Folios": non-demat folios, the same accounts the CAMS CAS reports.
            listed_folios = {a for mf in demat.funds if (a := _store_folio_holding(ctx, mf, owner, st.as_of))}
            if owner is not None:
                reconcile.close_unlisted_folios(s, ctx.source_ref, owner, st.as_of, listed_folios)
            continue
        dp = resolve.institution(s, demat.name, InstitutionKind.BROKER)
        acct = resolve.account(
            s,
            kind=AccountKind.DEMAT,
            identifier=demat.identifier,
            name=f"{dp.name} demat",
            owner_id=owner,
            institution_id=dp.id,
        )
        listed: set[int] = set()
        for inst, held in [
            *((_equity_instrument(s, eq), eq.held) for eq in demat.equities),
            *((_bond_instrument(s, bond), bond.held) for bond in demat.bonds),
            *((_fund_instrument(s, mf), mf.held) for mf in demat.funds),
        ]:
            if inst is not None:
                listed.add(inst.id)
                _record(ctx, acct.id, inst.id, st.as_of, held)
        reconcile.close_unlisted(s, ctx.source_ref, acct.id, st.as_of, listed)


def _record(ctx: ParseContext, account_id: int, instrument_id: int, as_of: date, held: Valued) -> None:
    record_holding(
        ctx.session,
        ctx.source_ref,
        account_id=account_id,
        instrument_id=instrument_id,
        as_of=as_of,
        units=held.units,
        price=held.price,
        value=held.value,
        cost=held.cost,
        record_price=held.quoted,
    )


def _equity_instrument(s: Session, eq: DematEquity) -> Instrument | None:
    kind, asset_class = classify.equity_kind(eq.isin, eq.name)
    inst = resolve.instrument(
        s,
        isin=eq.isin,
        amfi_code=None,
        kind=kind,
        name=eq.name or eq.isin,
        asset_class=asset_class,
        nse_symbol=eq.nse_symbol,
    )
    if inst is not None:
        reconcile.reclassify(inst, kind, asset_class)
        if kind == InstrumentKind.BOND:
            reconcile.apply_ncd_terms(inst)
    return inst


def _bond_instrument(s: Session, bond: DematBond) -> Instrument | None:
    kind, asset_class = classify.bond_kind(bond.isin, bond.name)
    inst = resolve.instrument(
        s,
        isin=bond.isin,
        amfi_code=None,
        kind=kind,
        name=bond.name or bond.isin,
        asset_class=asset_class,
        maturity_date=bond.maturity,
    )
    if inst is not None:
        reconcile.reclassify(inst, kind, asset_class)
        if not inst.terms:
            inst.terms = bond.terms
    return inst


def _fund_instrument(s: Session, mf: DematFund) -> Instrument | None:
    kind, asset_class = classify.fund(mf.name, mf.cas_type)
    inst = resolve.instrument(
        s,
        isin=mf.isin,
        amfi_code=mf.amfi,
        kind=kind,
        name=(mf.name or mf.isin or "").strip(),
        asset_class=asset_class,
        plan=classify.plan(mf.name),
        option=classify.option(mf.name),
    )
    if inst is not None:
        # A demat statement cuts long names ("...GOLD EXCHANGE"); the AMFI job later stores the full one.
        if InstrumentKind.ETF in (kind, classify.fund(inst.name)[0]):
            kind = InstrumentKind.ETF
        reconcile.reclassify(inst, kind, asset_class)
    return inst


def _store_folio_holding(ctx: ParseContext, mf: DematFund, owner: int | None, as_of: date) -> int | None:
    """Stores one folio holding; returns the folio's account id."""
    inst = _fund_instrument(ctx.session, mf)
    if inst is None or not mf.folio:
        return None
    acct = resolve.account(
        ctx.session,
        kind=AccountKind.MF_FOLIO,
        identifier=mf.folio,
        name=f"Folio {mf.folio}",
        owner_id=owner,
        institution_id=inst.issuer_id,
    )
    _record(ctx, acct.id, inst.id, as_of, mf.held)
    return acct.id
