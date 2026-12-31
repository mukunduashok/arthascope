"""Amazon Pay emails (no-reply@amazonpay.in) → transactions on the Amazon Pay balance.

Only what happens on the balance itself: payments made with it (Shopping Voucher, Gift Card, Wallet), money
added to the wallet, and credits to it (refunds, cashback, reward points). Payments made with UPI or a card
are in the bank's own alert and are not read here. See docs/design/05-bank-alerts.md.
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.time import IST
from app.db.enums import AccountKind, InstitutionKind, PaymentMethod
from app.db.models import BalanceSnapshot, CashTransaction
from app.domain import accounts, resolve
from app.ingest.message import FetchedEmail
from app.parsers.bank import UnknownTemplateError
from app.parsers.base import ParseContext, arrival_time, source_of
from app.parsers.text import lines, number

VERSION = "2"  # 2: payments to merchants and their refunds (these can duplicate a bank alert)

_AMT = r"₹\s*(?P<amt>\d[\d,]*(?:\.\d+)?)"
_DATE = r"(?P<date>\d{1,2} [A-Za-z]+ \d{4})"
_BALANCE = re.compile(r"Updated Amazon Pay Balance ₹\s*(?P<bal>\d[\d,]*(?:\.\d+)?)", re.I)
_REFERENCE = re.compile(r"(?:Reference ID|Gift Card ID) (?P<ref>\d+)")
_MENTIONS_AMOUNT = re.compile(
    r"Paid on Amount|was Approved|Received Amount|You have added|Cashback added to|successfully initiated"
)

_PAID = re.compile(
    r"Thank(?:s| you) for using Amazon (?:Pay Balance|(?:Shopping )?Vouchers?|(?:Pay )?Gift Cards?)\.?\s*"
    rf"Your payment was successful\s*\.?\s*Paid on Amount (?P<cp>.+?) {_AMT}"
    rf".*?Order ID (?P<ref>[\w-]+)\.{{0,3}} Order Date {_DATE}"
)
# Paid through Amazon Pay to a merchant. The mail does not say what funded it (UPI, a card or the balance), so
# when the bank sends its own alert the same money is listed twice; you can delete or exclude one of them.
_MERCHANT_PAID = re.compile(
    rf"Your payment to (?P<cp>.+?) was Approved Paid to Amount .+? {_AMT} .*?"
    r"Transaction ID (?P<ref>[\w-]+) Payment date \w+, (?P<date>\d{1,2} \w+, ?\d{4})"
)
_MERCHANT_REFUND = re.compile(
    r"Your refund of ₹\s*[\d,.]+ for (?P<cp>.+?) is successfully initiated Transaction ID (?P<ref>[\w-]+) "
    rf".*?Eligible Refund Amount {_AMT} Refund Date \w+, (?P<date>\d{{1,2}} \w+, ?\d{{4}})"
)
_ADDED = re.compile(
    rf"You have added {_AMT} successfully to your Amazon Pay Wallet.*?"
    rf"Order ID (?P<ref>[\w-]+)\.{{0,3}} Order Date {_DATE}"
)
_RECEIVED = re.compile(
    r"Received Amount Amazon [^₹]+? ₹\s*(?P<amt>\d[\d,]*(?:\.\d+)?)"
    r"|Cashback added to Amount Amazon Pay balance ₹\s*(?P<amt2>\d[\d,]*(?:\.\d+)?)"
)
_CREDIT_KINDS = (("refund", "refund"), ("cashback", "cashback"), ("reward", "reward points"))


@dataclass(frozen=True, slots=True)
class Entry:
    amount: Decimal  # signed: < 0 money left the balance
    on: date
    description: str
    counterparty: str | None
    reference: str | None
    dedupe_key: str | None  # None: the email itself
    balance: Decimal | None
    sentence: str


def read_entry(email: FetchedEmail) -> Entry | None:
    """The transaction in an Amazon Pay email, None if it is not one on the balance."""
    text = " ".join(lines(email.text, email.html))
    bal = _BALANCE.search(text)
    balance = number(bal.group("bal")) if bal else None
    received_on = email.received_at.astimezone(IST).date()
    if m := _PAID.search(text):
        ref = m.group("ref")
        return Entry(
            -number(m.group("amt")),
            _date(m.group("date")),
            f"Amazon Pay balance to {m.group('cp')}",
            m.group("cp"),
            ref,
            f"amazonpay:paid:{ref}:{m.group('amt')}",
            balance,
            m.group(0)[:1000],
        )
    if m := _ADDED.search(text):
        ref = m.group("ref")
        return Entry(
            number(m.group("amt")),
            _date(m.group("date")),
            "Added to Amazon Pay Wallet",
            None,
            ref,
            f"amazonpay:added:{ref}",
            balance,
            m.group(0)[:1000],
        )
    if m := _MERCHANT_PAID.search(text):
        ref = m.group("ref")
        return Entry(
            -number(m.group("amt")),
            _date(m.group("date")),
            f"Amazon Pay to {m.group('cp')}",
            m.group("cp"),
            ref,
            f"amazonpay:txn:{ref}",
            balance,
            m.group(0)[:1000],
        )
    if m := _MERCHANT_REFUND.search(text):
        ref, amt = m.group("ref"), m.group("amt")
        day = _date(m.group("date"))
        return Entry(
            number(amt),
            day,
            f"Amazon Pay refund from {m.group('cp')}",
            m.group("cp"),
            ref,
            f"amazonpay:refund:{ref}:{day.isoformat()}:{amt}",
            balance,
            m.group(0)[:1000],
        )
    if m := _RECEIVED.search(text):
        amount = m.group("amt") or m.group("amt2")
        found = _REFERENCE.search(text)
        ref = found.group("ref") if found else None
        kind = next((name for word, name in _CREDIT_KINDS if word in email.subject.lower()), "credit")
        return Entry(
            number(amount),
            received_on,
            f"Amazon Pay {kind}",
            None,
            ref,
            f"amazonpay:in:{ref}" if ref else None,
            balance,
            m.group(0)[:1000],
        )
    if _MENTIONS_AMOUNT.search(text):
        raise UnknownTemplateError
    return None


def _date(text: str) -> date:
    text = text.replace(",", "")
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError("Unrecognised Amazon Pay date")


def parse(email: FetchedEmail, ctx: ParseContext) -> bool:
    entry = read_entry(email)
    if entry is None:
        return False
    s: Session = ctx.session
    account_id = _account(ctx)
    source = source_of(ctx.source_ref)
    s.execute(
        insert(CashTransaction)
        .values(
            account_id=account_id,
            occurred_on=entry.on,
            occurred_at=arrival_time(entry.on, email.received_at),
            amount=entry.amount,
            description=entry.description,
            raw_description=entry.sentence,
            counterparty=entry.counterparty,
            payment_method=PaymentMethod.WALLET,
            reference=entry.reference,
            balance_after=entry.balance,
            source=source,
            source_ref=ctx.source_ref,
            dedupe_key=entry.dedupe_key or f"gmail:{ctx.source_ref}",
        )
        .on_conflict_do_nothing()
    )
    if entry.balance is not None:
        s.execute(
            insert(BalanceSnapshot)
            .values(
                account_id=account_id,
                as_of=email.received_at.astimezone(UTC),
                balance=entry.balance,
                source=source,
                source_ref=ctx.source_ref,
            )
            .on_conflict_do_nothing()
        )
    return True


def _account(ctx: ParseContext) -> int:
    """One Amazon Pay balance per mailbox (each person has their own)."""
    s = ctx.session
    amazon = resolve.institution(s, "AMAZON PAY", InstitutionKind.PLATFORM)
    return resolve.account(
        s,
        kind=AccountKind.WALLET,
        identifier=f"amazon-pay-{ctx.mailbox_id or 0}",
        name="Amazon Pay Balance",
        owner_id=accounts.mailbox_owner(s, ctx.mailbox_id),
        institution_id=amazon.id,
    ).id
