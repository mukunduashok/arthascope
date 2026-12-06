"""Money moving between your own accounts, or into / out of your investments, is not spending.

Run after categorisation (it may override `import`ed categories, never `user` ones). Each rule only links
when the match is unambiguous. See docs/design/08-transfers.md.

1. Investment cash flows: a bank debit/credit equal to the net of one holding's transactions on a day
   (e.g. SIP 4,999.75 + stamp duty 0.25 = 5,000 debit) → linked, category Investment.
2. The alert names one of your accounts ("credited to the account ending xx2201") → Transfer.
3. Card bill payments ("Credit Card Payment", CRED, …) → Transfer (to the card, when it's clear which).
4. A debit in one of your accounts and a credit of the same amount in another, within 2 days → Transfer.
"""

import logging
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import AccountKind, CategorySource, InvestmentTxnKind
from app.db.models import Account, CashTransaction, Category, InvestmentTransaction

log = logging.getLogger(__name__)

_OWN_KINDS = {AccountKind.SAVINGS, AccountKind.CURRENT, AccountKind.CREDIT_CARD, AccountKind.WALLET}
# "account ending xx2201", "A/c x2201", "account **2208", or a bare masked number ("IMPS-…-xxxxxxxxxx2202-…").
_ACCOUNT_MENTION = re.compile(r"(?:account ending|A/c|account) \**x*(\d{3,})|\bx{4,}(\d{3,})", re.I)
CARD_BILL = re.compile(
    r"CREDIT CARD (?:BILL )?PAYMENT|CARD BILL|\bCC PAYMENT\b|\bCRED\b|CREDITCARD|\bHDFC CC\b", re.I
)
_CASH_KINDS = {
    InvestmentTxnKind.BUY,
    InvestmentTxnKind.SIP,
    InvestmentTxnKind.CONTRIBUTION,
    InvestmentTxnKind.SELL,
    InvestmentTxnKind.COUPON,
    InvestmentTxnKind.MATURITY,
    InvestmentTxnKind.PRINCIPAL_REPAYMENT,
    InvestmentTxnKind.DIVIDEND_PAYOUT,
    InvestmentTxnKind.TAX,
    InvestmentTxnKind.WITHDRAWAL,
}
# A bank debit comes before the units are allotted; a credit (coupon, redemption) on or after the record date.
_INVESTMENT_WINDOW = (timedelta(days=-5), timedelta(days=3))
_PAIR_WINDOW = timedelta(days=2)
_MIN_PAIR_AMOUNT = Decimal(100)


@dataclass(frozen=True, slots=True)
class Stats:
    investments: int
    named_accounts: int
    card_bills: int
    pairs: int


def detect(session: Session, *, since: date | None = None) -> Stats:
    """Find transfers and investment cash flows. With `since`, only transactions from that day on are
    candidates (what a regular sync adds); otherwise the whole history is matched. Does not commit."""
    accounts = session.scalars(select(Account).where(Account.kind.in_(_OWN_KINDS))).all()
    categories = {c.name: c.id for c in session.scalars(select(Category).where(Category.parent_id.is_(None)))}
    query = select(CashTransaction).where(
        CashTransaction.deleted_at.is_(None),
        CashTransaction.counter_account_id.is_(None),
        CashTransaction.category_source.is_distinct_from(CategorySource.USER),
        CashTransaction.category_source.is_distinct_from(CategorySource.MATCH),
    )
    if since is not None:
        query = query.where(CashTransaction.occurred_on >= since)
    open_txns = list(session.scalars(query))
    stats = Stats(
        investments=_investments(session, open_txns, categories.get("Investment")),
        named_accounts=_named_accounts(open_txns, accounts, categories.get("Transfer")),
        card_bills=_card_bills(open_txns, accounts, categories.get("Transfer")),
        pairs=_pairs(open_txns, categories.get("Transfer")),
    )
    session.flush()
    log.info("Transfers detected: %s", stats)
    return stats


def is_card_bill(text: str) -> bool:
    """A credit card bill payment, from the payer's alert text."""
    return bool(CARD_BILL.search(text))


def _mark(t: CashTransaction, category_id: int | None, counter_account_id: int | None = None) -> None:
    t.category_id, t.category_source = category_id, CategorySource.MATCH
    t.counter_account_id = counter_account_id


def _unlinked(txns: list[CashTransaction]) -> list[CashTransaction]:
    return [t for t in txns if t.category_source != CategorySource.MATCH]


def _investments(s: Session, txns: list[CashTransaction], category_id: int | None) -> int:
    groups: defaultdict[tuple[int, int, date], list[InvestmentTransaction]] = defaultdict(list)
    for it in s.scalars(
        select(InvestmentTransaction).where(
            InvestmentTransaction.cash_transaction_id.is_(None),
            InvestmentTransaction.deleted_at.is_(None),
            InvestmentTransaction.kind.in_(_CASH_KINDS),
        )
    ):
        if it.details.get("by") != "employer":  # employer NPS contributions never touch your bank
            groups[(it.account_id, it.instrument_id, it.trade_date)].append(it)
    by_amount: defaultdict[Decimal, list[CashTransaction]] = defaultdict(list)
    for t in _unlinked(txns):
        by_amount[t.amount].append(t)

    linked = 0
    used: set[int] = set()
    for (_, _, on), items in sorted(groups.items(), key=lambda kv: kv[0][2]):
        net = sum((i.amount for i in items), Decimal(0))
        lo, hi = on + _INVESTMENT_WINDOW[0], on + _INVESTMENT_WINDOW[1]
        candidates = sorted(
            (t for t in by_amount.get(net, []) if lo <= t.occurred_on <= hi and t.id not in used),
            key=lambda t: abs((t.occurred_on - on).days),
        )
        if net == 0 or not candidates:
            continue
        # Same-amount SIPs a few days apart: take the nearest debit, only if it is clearly the nearest.
        gaps = [abs((t.occurred_on - on).days) for t in candidates[:2]]
        if len(gaps) == 2 and gaps[0] == gaps[1]:
            continue
        cash = candidates[0]
        used.add(cash.id)
        _mark(cash, category_id)
        for i in items:
            i.cash_transaction_id = cash.id
        linked += 1
    return linked


def _own_account_for(digits: str, accounts: Sequence[Account], exclude: int) -> int | None:
    matches = [
        a.id
        for a in accounts
        if a.id != exclude and a.identifier and len(a.identifier) >= 3 and digits.endswith(a.identifier)
    ]
    return matches[0] if len(matches) == 1 else None


def _named_accounts(txns: list[CashTransaction], accounts: Sequence[Account], category_id: int | None) -> int:
    n = 0
    for t in _unlinked(txns):
        m = _ACCOUNT_MENTION.search(f"{t.counterparty or ''} {t.raw_description or ''}")
        if m and (other := _own_account_for(m.group(1) or m.group(2), accounts, t.account_id)) is not None:
            _mark(t, category_id, other)
            n += 1
    return n


def _card_bills(txns: list[CashTransaction], accounts: Sequence[Account], category_id: int | None) -> int:
    by_id = {a.id: a for a in accounts}
    n = 0
    for t in _unlinked(txns):
        text = f"{t.counterparty or ''} {t.description or ''}"
        if t.amount >= 0 or by_id.get(t.account_id) is None or not is_card_bill(text):
            continue
        if by_id[t.account_id].kind == AccountKind.CREDIT_CARD:
            continue
        payer_bank = by_id[t.account_id].institution_id
        cards = [
            a.id for a in accounts if a.kind == AccountKind.CREDIT_CARD and a.institution_id == payer_bank
        ]
        _mark(t, category_id, cards[0] if len(cards) == 1 else None)
        n += 1
    return n


def _pairs(txns: list[CashTransaction], category_id: int | None) -> int:
    open_ = [t for t in _unlinked(txns) if abs(t.amount) >= _MIN_PAIR_AMOUNT]
    credits: defaultdict[Decimal, list[CashTransaction]] = defaultdict(list)
    for t in open_:
        if t.amount > 0:
            credits[t.amount].append(t)

    def near(a: CashTransaction, b: CashTransaction) -> bool:
        return a.account_id != b.account_id and abs(a.occurred_on - b.occurred_on) <= _PAIR_WINDOW

    n = 0
    for debit in (t for t in open_ if t.amount < 0):
        matches = [
            c
            for c in credits.get(-debit.amount, [])
            if near(debit, c) and c.category_source != CategorySource.MATCH
        ]
        if len(matches) != 1:
            continue
        credit = matches[0]
        # The credit must not fit any other debit either.
        rivals = [
            d
            for d in open_
            if d.amount == debit.amount
            and d is not debit
            and d.category_source != CategorySource.MATCH
            and near(d, credit)
        ]
        if rivals:
            continue
        _mark(debit, category_id, credit.account_id)
        _mark(credit, category_id, debit.account_id)
        n += 1
    return n
