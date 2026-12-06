"""Rules for fitting what a statement says into what the app already holds (design 03, §4).

Used by every importer of holdings: what a statement no longer lists is closed, instruments are corrected
to the statement's classification, and demat mutual funds that a CAMS folio also reports are merged.
"""

import logging
import re
from collections import defaultdict
from collections.abc import Collection
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.db.enums import AccountKind, AssetClass, InstrumentKind
from app.db.models import Account, HoldingSnapshot, Instrument, InvestmentTransaction
from app.domain.holdings import close_holding

log = logging.getLogger(__name__)

# An NCD is named "ACME 9.57 10062025": coupon (%), then maturity date (ddmmyyyy).
_NCD_NAME_RE = re.compile(r"\s(\d+(?:\.\d+)?)\s(\d{8})$")


def reclassify(inst: Instrument, kind: InstrumentKind, asset_class: AssetClass) -> None:
    """Statements classify by ISIN and name, so they correct what an earlier version stored."""
    inst.kind = kind
    if asset_class != AssetClass.OTHER:
        inst.asset_class = asset_class


def apply_ncd_terms(inst: Instrument) -> None:
    match = _NCD_NAME_RE.search(inst.name)
    if match is None:
        return
    try:
        maturity = datetime.strptime(match.group(2), "%d%m%Y").date()
    except ValueError:
        return
    if inst.maturity_date is None:
        inst.maturity_date = maturity
    if not inst.terms:
        inst.terms = {"coupon_rate": match.group(1)}


def close_unlisted(
    s: Session, source_ref: str, account_id: int, as_of: date, listed: Collection[int]
) -> None:
    """A statement lists everything an account holds. What an earlier statement listed and this one does
    not is gone (sold, redeemed, matured): record zero units so it is no longer valued."""
    latest = s.scalars(
        select(HoldingSnapshot)
        .where(HoldingSnapshot.account_id == account_id, HoldingSnapshot.as_of <= as_of)
        .order_by(HoldingSnapshot.instrument_id, HoldingSnapshot.as_of.desc())
        .ext(distinct_on(HoldingSnapshot.instrument_id))
    ).all()
    for snap in latest:
        if snap.as_of < as_of and snap.instrument_id not in listed and snap.units and snap.units > 0:
            close_holding(s, source_ref, account_id=account_id, instrument_id=snap.instrument_id, as_of=as_of)


def close_unlisted_folios(
    s: Session, source_ref: str, owner_id: int, as_of: date, listed: Collection[int]
) -> None:
    """Folios of this owner missing from the statement's folio section are fully redeemed. (Folios that
    belong to a demat account are reported through it.)"""
    if not listed:
        return
    folios = s.scalars(
        select(Account.id).where(
            Account.kind == AccountKind.MF_FOLIO,
            Account.owner_id == owner_id,
            Account.id.not_in(listed),
            ~Account.details.has_key("demat_account_id"),
        )
    ).all()
    for account_id in folios:
        close_unlisted(s, source_ref, account_id, as_of, ())


def link_demat_mutual_funds(s: Session, instrument_ids: Collection[int] | None = None) -> None:
    """Move MF snapshots of demat accounts onto the CAMS folio that holds exactly the same units.
    `instrument_ids` limits the work to funds an import just touched (default: every fund)."""
    if instrument_ids is not None and not instrument_ids:
        return
    query = (
        select(HoldingSnapshot, Account)
        .join(Account, HoldingSnapshot.account_id == Account.id)
        .join(Instrument, HoldingSnapshot.instrument_id == Instrument.id)
        .where(Account.kind == AccountKind.DEMAT, Instrument.kind == InstrumentKind.MUTUAL_FUND)
    )
    if instrument_ids is not None:
        query = query.where(HoldingSnapshot.instrument_id.in_(instrument_ids))
    demat_rows = s.execute(query).all()
    if not demat_rows:
        return

    # Everything the matching needs, fetched once: candidate folios, their snapshots and transactions.
    funds = {snap.instrument_id for snap, _ in demat_rows}
    folios: dict[tuple[int | None, int], dict[int, Account]] = defaultdict(dict)
    folio_snaps: defaultdict[tuple[int, int], list[tuple[date, Decimal | None]]] = defaultdict(list)
    for folio, instrument_id, as_of, units in s.execute(
        select(Account, HoldingSnapshot.instrument_id, HoldingSnapshot.as_of, HoldingSnapshot.units)
        .join(HoldingSnapshot, HoldingSnapshot.account_id == Account.id)
        .where(Account.kind == AccountKind.MF_FOLIO, HoldingSnapshot.instrument_id.in_(funds))
    ):
        folios[folio.owner_id, instrument_id][folio.id] = folio
        folio_snaps[folio.id, instrument_id].append((as_of, units))
    folio_txns: defaultdict[tuple[int, int], list[tuple[date, Decimal | None]]] = defaultdict(list)
    if folio_snaps:
        for account_id, instrument_id, trade_date, units in s.execute(
            select(
                InvestmentTransaction.account_id,
                InvestmentTransaction.instrument_id,
                InvestmentTransaction.trade_date,
                InvestmentTransaction.units,
            ).where(
                InvestmentTransaction.account_id.in_({a for a, _ in folio_snaps}),
                InvestmentTransaction.instrument_id.in_(funds),
                InvestmentTransaction.deleted_at.is_(None),
            )
        ):
            folio_txns[account_id, instrument_id].append((trade_date, units))

    unmatched = 0
    for snap, demat in demat_rows:
        matches = [
            f
            for f in folios.get((demat.owner_id, snap.instrument_id), {}).values()
            if _units_on(
                folio_snaps[f.id, snap.instrument_id], folio_txns[f.id, snap.instrument_id], snap.as_of
            )
            == snap.units
        ]
        if len(matches) != 1:
            unmatched += 1
            continue
        folio = matches[0]
        held = folio_snaps[folio.id, snap.instrument_id]
        if any(as_of == snap.as_of for as_of, _ in held):
            s.delete(snap)
        else:
            snap.account_id = folio.id
            held.append((snap.as_of, snap.units))
        folio.details = {**folio.details, "demat_account_id": demat.id}
    s.flush()
    if unmatched:
        log.info("CAS: %d demat MF holding(s) kept separate (no single exact folio match)", unmatched)


def _units_on(
    snaps: list[tuple[date, Decimal | None]], txns: list[tuple[date, Decimal | None]], on: date
) -> Decimal | None:
    """Units of a folio on a date: nearest snapshot, adjusted by the transactions in between."""
    snap = min(snaps, key=lambda r: abs((r[0] - on).days), default=None)
    if snap is None or snap[1] is None:
        return None
    lo, hi = sorted((snap[0], on))
    moved = sum((u for d, u in txns if u is not None and lo < d <= hi), Decimal(0))
    return snap[1] + moved if on > snap[0] else snap[1] - moved
