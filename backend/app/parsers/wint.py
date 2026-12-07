"""Wint Wealth emails: bond order receipts, interest / principal credits and maturities.

See docs/design/04-wint-nps-parsers.md. Other Wint emails (payment confirmations, marketing) are ignored:
the order receipt carries everything the confirmations do.
"""

import re
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.enums import AccountKind, AssetClass, InstitutionKind, InstrumentKind, InvestmentTxnKind
from app.db.models import Account, HoldingSnapshot, Institution, Instrument, InvestmentTransaction
from app.domain import resolve
from app.ingest.message import FetchedEmail
from app.parsers.base import ParseContext, source_of
from app.parsers.text import day, label_key, labelled_values, lines, money, percent

VERSION = "3"  # 2: older emails without ISIN (matched by bond name), ordinal dates. 3: 2024 receipts

_PLATFORM = "WINT SECURITIES PRIVATE LIMITED"
_RECEIPT_LABELS = {
    label_key(x)
    for x in (
        "Order ID",
        "Product Name",
        "ISIN",
        "Security Name",
        "Security Nature",
        "Coupon Rate",
        "YTM Rate",
        "Face Value Per Unit",
        "Principal Repayment",
        "Interest Payment Date",
        "Maturity Date",
        "Number of Units",
        "Order Date and Time",
        "Clean Price Per Unit",
        "Accrued Interest Per Unit",
        "Total Accrued Interest",
        "Brokerage",
        "Stamp Duty",
        "Total Investment Amount",
        # 2024-25 receipts
        "XIRR Rate (YTM)",
        "Settlement Amount",
    )
}
_CREDIT_LABELS = {
    label_key(x)
    for x in (
        "ISIN",
        "Interest",
        "Payout Date",
        "Date of payout",
        "Interest amount (Pre-TDS)",
        "TDS deducted",
        "Principal amount credited",
        "Principal repaid",
    )
}
_FREQUENCIES = {"monthly", "quarterly", "half-yearly", "half yearly", "yearly", "annually", "at maturity"}
_DP_RE = re.compile(r"DP ID:\s*(IN\d{6})")
_CLIENT_RE = re.compile(r"CLIENT ID:\s*(\d{8})")
_SUBJECT_NAME_RE = re.compile(r"\bfor (.+?)(?: is here)?\s*(?:🎉)?$")


def parse(email: FetchedEmail, ctx: ParseContext) -> bool:
    subject = email.subject
    if subject.startswith("Your order receipt for"):
        return _order_receipt(email, ctx)
    if "Just Credited" in subject or "Asset Matured" in subject:
        return _credit(email, ctx)
    return False


def _order_receipt(email: FetchedEmail, ctx: ParseContext) -> bool:
    body = lines(email.text, email.html)
    v = labelled_values(body, _RECEIPT_LABELS)
    total = money(v.get("TOTALINVESTMENTAMOUNT") or v.get("SETTLEMENTAMOUNT"))
    isin, units = v.get("ISIN"), money(v.get("NUMBEROFUNITS"))
    trade_date = day(v.get("ORDERDATEANDTIME"))
    if not isin or units is None or total is None or trade_date is None:
        raise ValueError("Wint receipt without ISIN / units / amount / date")
    s = ctx.session
    text = "\n".join(body)
    dp, client = _DP_RE.search(text), _CLIENT_RE.search(text)
    inst = _bond(s, isin, v.get("PRODUCTNAME") or v.get("SECURITYNAME") or isin)
    for alias in (v.get("PRODUCTNAME"), v.get("SECURITYNAME")):
        if alias:
            _add_alias(inst, alias)
    account = _demat_account(s, dp.group(1) + client.group(1)) if dp and client else _wint_account(s, inst.id)
    terms = {
        "security_name": v.get("SECURITYNAME"),
        "security_nature": v.get("SECURITYNATURE"),
        "coupon_rate_pct": _str(percent(v.get("COUPONRATE"))),
        "face_value": _str(money(v.get("FACEVALUEPERUNIT"))),
        "principal_repayment": v.get("PRINCIPALREPAYMENT"),
        "interest_payment": v.get("INTERESTPAYMENTDATE"),
    }
    inst.terms = {**{k: val for k, val in terms.items() if val}, **inst.terms}
    if inst.maturity_date is None:
        inst.maturity_date = day(v.get("MATURITYDATE"))
    charges = (money(v.get("BROKERAGE")) or Decimal(0)) + (money(v.get("STAMPDUTY")) or Decimal(0))
    _insert_txn(
        s,
        ctx,
        account.id,
        inst.id,
        trade_date,
        InvestmentTxnKind.BUY,
        amount=-total,
        units=units,
        price=money(v.get("CLEANPRICEPERUNIT")),
        charges=charges,
        details={
            k: val
            for k, val in {
                "order_id": v.get("ORDERID"),
                "ytm_pct": _str(percent(v.get("YTMRATE") or v.get("XIRRRATEYTM"))),
                "accrued_interest": _str(money(v.get("TOTALACCRUEDINTEREST"))),
            }.items()
            if val
        },
        dedupe_key=f"wint:order:{v.get('ORDERID') or email.gmail_id}",
    )
    return True


def _credit(email: FetchedEmail, ctx: ParseContext) -> bool:
    body = lines(email.text, email.html)
    v = labelled_values(body, _CREDIT_LABELS)
    isin = v.get("ISIN")
    paid_on = day(v.get("PAYOUTDATE") or v.get("DATEOFPAYOUT")) or email.received_at.date()
    s = ctx.session
    name_match = _SUBJECT_NAME_RE.search(email.subject)
    name = name_match.group(1).strip() if name_match else None
    if isin:
        inst = _bond(s, isin, name or isin)
    elif name:
        inst = _bond_by_name(s, name)  # older emails carry no ISIN
    else:
        raise ValueError("Wint credit email without ISIN or bond name")
    if name:
        _add_alias(inst, name)
    frequency = v.get("INTEREST", "").lower()
    if frequency in _FREQUENCIES and "coupon_frequency" not in inst.terms:
        inst.terms = {**inst.terms, "coupon_frequency": frequency}
    account = _wint_account(s, inst.id)
    matured = "Asset Matured" in email.subject
    rows: list[tuple[InvestmentTxnKind, Decimal]] = []
    principal = money(v.get("PRINCIPALAMOUNTCREDITED") or v.get("PRINCIPALREPAID"))
    if principal:
        rows.append(
            (InvestmentTxnKind.MATURITY if matured else InvestmentTxnKind.PRINCIPAL_REPAYMENT, principal)
        )
    interest = money(v.get("INTERESTAMOUNTPRETDS"))
    if interest:
        rows.append((InvestmentTxnKind.COUPON, interest))
    tds = money(v.get("TDSDEDUCTED"))
    if tds:
        rows.append((InvestmentTxnKind.TAX, -tds))
    if not rows:
        raise ValueError("Wint credit email without amounts")
    for kind, amount in rows:
        _insert_txn(
            s,
            ctx,
            account.id,
            inst.id,
            paid_on,
            kind,
            amount=amount,
            units=None,
            price=None,
            charges=Decimal(0),
            details={},
            dedupe_key=f"wint:{kind}:{inst.isin or inst.name}:{paid_on}",
        )
    return True


# --- Helpers -----------------------------------------------------------------------------------


def _bond(s: Session, isin: str, name: str) -> Instrument:
    inst = resolve.instrument(
        s, isin=isin, amfi_code=None, kind=InstrumentKind.BOND, name=name, asset_class=AssetClass.DEBT
    )
    if inst is None:
        raise ValueError("Wint bond without an ISIN")
    return inst


def _add_alias(inst: Instrument, name: str) -> None:
    aliases = list(inst.terms.get("aliases", []))
    if name not in aliases and name != inst.isin:
        inst.terms = {**inst.terms, "aliases": [*aliases, name]}


def _bond_by_name(s: Session, name: str) -> Instrument:
    """The bond Wint called `name` (its name or a recorded alias); a name-only placeholder if none or many."""
    matches = s.scalars(
        select(Instrument).where(
            Instrument.kind == InstrumentKind.BOND,
            or_(
                func.lower(Instrument.name) == name.lower(),
                Instrument.terms["aliases"].contains([name]),
            ),
        )
    ).all()
    with_isin = [m for m in matches if m.isin]
    if len(with_isin) == 1:
        return with_isin[0]
    if len(matches) == 1:
        return matches[0]
    placeholder = Instrument(
        kind=InstrumentKind.BOND, name=name, asset_class=AssetClass.DEBT, terms={"aliases": [name]}
    )
    s.add(placeholder)
    s.flush()
    return placeholder


def _demat_account(s: Session, identifier: str) -> Account:
    platform = resolve.institution(s, _PLATFORM, InstitutionKind.BROKER)
    return resolve.account(
        s,
        kind=AccountKind.DEMAT,
        identifier=identifier,
        name=f"{platform.name} demat",
        owner_id=None,
        institution_id=platform.id,
    )


def _wint_account(s: Session, instrument_id: int) -> Account:
    """Account holding this bond: one with its snapshot or transactions, else the only Wint demat,
    else a 'Wint Wealth' platform account (credit emails carry no DP / client id)."""
    holder = s.scalar(
        select(Account)
        .join(HoldingSnapshot, HoldingSnapshot.account_id == Account.id)
        .where(HoldingSnapshot.instrument_id == instrument_id)
        .order_by(HoldingSnapshot.as_of.desc())
        .limit(1)
    ) or s.scalar(
        select(Account)
        .join(InvestmentTransaction, InvestmentTransaction.account_id == Account.id)
        .where(InvestmentTransaction.instrument_id == instrument_id)
        .limit(1)
    )
    if holder:
        return holder
    wint_demats = s.scalars(
        select(Account)
        .join(Institution, Account.institution_id == Institution.id)
        .where(Account.kind == AccountKind.DEMAT, Institution.name.ilike("%WINT%"))
    ).all()
    if len(wint_demats) == 1:
        return wint_demats[0]
    platform = resolve.institution(s, _PLATFORM, InstitutionKind.BROKER)
    return resolve.account(
        s,
        kind=AccountKind.BOND_PLATFORM,
        identifier="wint",
        name="Wint Wealth",
        owner_id=None,
        institution_id=platform.id,
    )


def _insert_txn(
    s: Session,
    ctx: ParseContext,
    account_id: int,
    instrument_id: int,
    trade_date: date,
    kind: InvestmentTxnKind,
    *,
    amount: Decimal,
    units: Decimal | None,
    price: Decimal | None,
    charges: Decimal,
    details: dict[str, str],
    dedupe_key: str,
) -> None:
    s.execute(
        insert(InvestmentTransaction)
        .values(
            account_id=account_id,
            instrument_id=instrument_id,
            trade_date=trade_date,
            kind=kind,
            units=units,
            price=price,
            amount=amount,
            charges=charges,
            details=details,
            source=source_of(ctx.source_ref),
            source_ref=ctx.source_ref,
            dedupe_key=dedupe_key,
        )
        .on_conflict_do_nothing()
    )


def _str(value: Decimal | None) -> str | None:
    return None if value is None else str(value)
