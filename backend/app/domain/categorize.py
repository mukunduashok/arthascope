"""Merchants and categories for cash transactions. Rules first; AI comes later for what's left.

Priority (first match wins): your own choice (`user` / `import`, never changed here) → the merchant's
remembered category → keyword / payment-method rules → left uncategorised.
See docs/design/07-categories.md.
"""

import logging
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.enums import CategorySource, PaymentMethod
from app.db.models import CashTransaction, Category, Merchant
from app.domain import transfers

log = logging.getLogger(__name__)

# Sources this module may (re)write. `user` and `import` are your decisions and are left alone.
_AUTOMATIC = (CategorySource.RULE, CategorySource.MERCHANT)

# (pattern on merchant name / description, category). Order matters: first match wins.
RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(p, re.I), c)
    for p, c in [
        (r"\bSALARY\b|\bPAYROLL\b|\bINT\.?\s?PD\b|INTEREST", "Income"),
        (transfers.CARD_BILL.pattern + r"|AUTOPAY", "Transfer"),
        (
            r"ZERODHA|GROWW|KUVERA|COIN BY|INDIAN CLEARING|\bICCL\b|NSE CLEARING|WINT|\bNPS\b|MUTUAL FUND",
            "Investment",
        ),
        (
            r"SWIGGY|ZOMATO|DOMINO|MCDONALD|\bKFC\b|STARBUCKS|CAFE|RESTAURANT|BHAVAN|BAKERY|\bTEA\b|COFFEE|JUICE|"
            r"BIRYANI|DHABA|FOOD|HOTEL|SWEETS|JIGARTHANDA",
            "Food & Dining",
        ),
        (
            r"BIGBASKET|BLINKIT|ZEPTO|INSTAMART|DMART|RELIANCE FRESH|MORE RETAIL|SUPERMARKET|MINIMART|PROVISION|"
            r"VEGETABLE|FRUIT|\bMILK\b|DAIRY|CHICKEN|MUTTON|\bMEAT\b|\bFISH\b|GROCER",
            "Groceries",
        ),
        (
            r"AMAZON|FLIPKART|MYNTRA|\bAJIO\b|MEESHO|NYKAA|SILKS|TEXTILE|DECATHLON|CROMA|RELIANCE DIGITAL|"
            r"TRENDS|LIFESTYLE|IKEA",
            "Shopping",
        ),
        (r"IRCTC|MAKEMYTRIP|GOIBIBO|REDBUS|INDIGO|AIR INDIA|AIRLINE|CLEARTRIP|\bOYO\b|YATRA", "Travel"),
        (
            r"\bUBER\b|\bOLA\b|RAPIDO|\bMETRO\b|PETROL|\bFUEL\b|HPCL|BPCL|IOCL|INDIAN OIL|FASTAG|PARKING|"
            r"\bTOLL\b",
            "Transportation",
        ),
        (
            r"ELECTRICITY|TNEB|TANGEDCO|BESCOM|AIRTEL|\bJIO\b|VODAFONE|BSNL|BROADBAND|FIBERNET|INDANE|BHARAT GAS|"
            r"\bHP GAS\b|WATER|TATA PLAY|RECHARGE|\bBBPS\b|BILLDESK",
            "Bills & Utilities",
        ),
        (r"NETFLIX|HOTSTAR|PRIME VIDEO|SPOTIFY|BOOKMYSHOW|\bPVR\b|\bINOX\b|YOUTUBE", "Entertainment"),
        (
            r"PHARMA|MEDICAL|APOLLO|MEDPLUS|HOSPITAL|CLINIC|DIAGNOSTIC|\bLABS?\b|\bGYM\b|CULT\.?FIT|\b1MG\b|"
            r"NETMEDS",
            "Health & Fitness",
        ),
        (r"SALON|SALOON|\bSPA\b|PARLOU?R", "Personal Care"),
        (r"SCHOOL|COLLEGE|UDEMY|COURSERA|TUITION|ACADEMY", "Education"),
        (r"TEMPLE|DEVASTHANAM|KOVIL|CHURCH|MOSQUE|POOJA", "Devotional"),
        (r"DONATION|CHARITY", "Charity"),
    ]
]


class CategoryScope(StrEnum):
    """Which of a merchant's transactions a category you set applies to."""

    THIS = "this"  # only the one you changed; the merchant remembers nothing
    PAST = "past"  # also the earlier ones; the merchant remembers nothing
    FUTURE = "future"  # also the later and new ones; the earlier ones keep their category
    ALL = "all"  # earlier, later and new ones


@dataclass(frozen=True, slots=True)
class Stats:
    merchants_linked: int
    categorised: int
    uncategorised: int


def merchant_key(txn: CashTransaction) -> tuple[str, str] | None:
    """(normalised key, display name). A readable UPI id beats a name; banks often mask the VPA with '*'."""
    vpa = (txn.counterparty_vpa or "").strip().lower()
    name = " ".join(re.sub(r"[^A-Za-z0-9&' ]+", " ", txn.counterparty or "").split())
    if vpa and "*" not in vpa:
        return f"vpa:{vpa}", name.title() or vpa
    if name and not re.fullmatch(r"[\d ]+", name):
        return f"name:{name.upper()}", name.title()
    return None


def description_key(description: str) -> str:
    """The key of a merchant you named yourself for transactions that have no readable merchant."""
    return "desc:" + " ".join(description.lower().split())


def link_merchants(session: Session, txns: Iterable[CashTransaction]) -> int:
    """Set `merchant_id` on transactions that have none, creating merchants as needed. Transactions with
    no readable merchant only join one you named yourself (`rename_merchant`)."""
    pending = [t for t in txns if t.merchant_id is None]
    named = _named_by_description(session, pending)
    keys = {t.id: k for t in pending if (k := merchant_key(t))}
    if not keys:
        return len(named)
    existing = {
        m.merchant_key: m
        for m in session.scalars(
            select(Merchant).where(Merchant.merchant_key.in_({k for k, _ in keys.values()}))
        )
    }
    for t in pending:
        if t.id not in keys:
            continue
        key, display = keys[t.id]
        merchant = existing.get(key)
        if merchant is None:
            merchant = Merchant(merchant_key=key, display_name=display[:200])
            session.add(merchant)
            session.flush()
            existing[key] = merchant
        t.merchant_id = merchant.id
    return len(keys)


def _named_by_description(session: Session, pending: list[CashTransaction]) -> list[CashTransaction]:
    """Link the transactions with no merchant key to a merchant you named for their description."""
    nameless = [t for t in pending if merchant_key(t) is None]
    if not nameless:
        return []
    merchants = {
        m.merchant_key: m
        for m in session.scalars(
            select(Merchant).where(
                Merchant.merchant_key.in_({description_key(t.description) for t in nameless})
            )
        )
    }
    linked = []
    for t in nameless:
        if merchant := merchants.get(description_key(t.description)):
            t.merchant_id = merchant.id
            linked.append(t)
    return linked


def rename_merchant(session: Session, txn: CashTransaction, name: str) -> int:
    """Name the merchant of a transaction. A transaction without one (a masked UPI id, say) gets a merchant
    remembered by its description, which also names the other unlinked transactions with the same description
    and, through `link_merchants`, future ones. Returns how many transactions carry the name. Does not commit."""
    if txn.merchant_id is None:
        key = description_key(txn.description)
        merchant = session.scalar(select(Merchant).where(Merchant.merchant_key == key))
        if merchant is None:
            merchant = Merchant(merchant_key=key, display_name=name)
            session.add(merchant)
            session.flush()
        txn.merchant_id = merchant.id
        same = session.scalars(
            select(CashTransaction).where(
                CashTransaction.merchant_id.is_(None), CashTransaction.deleted_at.is_(None)
            )
        )
        for other in same:
            if description_key(other.description) == key:
                other.merchant_id = merchant.id
    else:
        merchant = session.get_one(Merchant, txn.merchant_id)
    merchant.display_name = name
    session.flush()
    return int(
        session.scalar(
            select(func.count()).where(
                CashTransaction.merchant_id == merchant.id, CashTransaction.deleted_at.is_(None)
            )
        )
        or 0
    )


def categorise(session: Session, txns: Iterable[CashTransaction]) -> tuple[int, int]:
    """Apply merchant memory and rules to transactions not decided by you. Returns (categorised, left)."""
    names = {c.name: c.id for c in session.scalars(select(Category))}
    txns = list(txns)
    merchant_ids = {t.merchant_id for t in txns if t.merchant_id}
    merchants = (
        {m.id: m for m in session.scalars(select(Merchant).where(Merchant.id.in_(merchant_ids)))}
        if merchant_ids
        else {}
    )
    done = left = 0
    for t in txns:
        if t.category_source not in (None, *_AUTOMATIC):
            continue
        merchant = merchants.get(t.merchant_id) if t.merchant_id else None
        category_id, source = None, None
        if merchant and merchant.category_id and _remembered_on(merchant, t):
            category_id, source = merchant.category_id, CategorySource.MERCHANT
        elif (name := _rule_category(t, merchant)) and name in names:
            category_id, source = names[name], CategorySource.RULE
        t.category_id, t.category_source = category_id, source
        if category_id:
            done += 1
        else:
            left += 1
    return done, left


def _remembered_on(merchant: Merchant, txn: CashTransaction) -> bool:
    return merchant.category_from is None or txn.occurred_on >= merchant.category_from


def _rule_category(t: CashTransaction, merchant: Merchant | None) -> str | None:
    if t.payment_method == PaymentMethod.ATM:
        return "Withdrawal"
    if t.payment_method == PaymentMethod.CASH and t.amount > 0:
        return "Deposit"
    text = " ".join(
        x for x in (merchant.display_name if merchant else None, t.counterparty, t.description) if x
    )
    return next((category for pattern, category in RULES if pattern.search(text)), None)


def refresh(session: Session, *, full: bool = True) -> Stats:
    """Link merchants and (re)categorise transactions not decided by you. Does not commit.

    `full` revisits every automatically categorised row too (after a rule or merchant change); otherwise only
    rows still without a category are tried, which keeps the cost per sync independent of history size."""
    automatic = CashTransaction.category_source.in_(_AUTOMATIC)
    undecided = CashTransaction.category_source.is_(None)
    txns = session.scalars(
        select(CashTransaction).where(
            CashTransaction.deleted_at.is_(None), or_(undecided, automatic) if full else undecided
        )
    ).all()
    linked = link_merchants(session, txns)
    done, left = categorise(session, txns)
    session.flush()
    stats = Stats(linked, done, left)
    log.info("Categories refreshed: %s", stats)
    return stats


def set_category(
    session: Session, txn: CashTransaction, category_id: int | None, *, scope: CategoryScope
) -> int:
    """Your choice for one transaction, extended to the merchant's other transactions as `scope` says.
    Transactions you set yourself are never changed. Returns how many other transactions changed.
    Does not commit."""
    txn.category_id = category_id
    txn.category_source = CategorySource.USER
    if scope is CategoryScope.THIS or txn.merchant_id is None:
        session.flush()
        return 0
    merchant = session.get_one(Merchant, txn.merchant_id)
    others = session.scalars(
        select(CashTransaction).where(
            CashTransaction.merchant_id == merchant.id,
            CashTransaction.id != txn.id,
            CashTransaction.deleted_at.is_(None),
            or_(CashTransaction.category_source.is_(None), CashTransaction.category_source.in_(_AUTOMATIC)),
        )
    ).all()
    before = {t.id: t.category_id for t in others}
    if scope is CategoryScope.PAST:
        for t in others:
            if t.occurred_on < txn.occurred_on:
                t.category_id, t.category_source = category_id, CategorySource.USER
    else:
        if scope is CategoryScope.FUTURE:
            # Earlier transactions keep the category the merchant gave them until now.
            for t in others:
                if t.occurred_on < txn.occurred_on and t.category_source == CategorySource.MERCHANT:
                    t.category_source = CategorySource.USER
        merchant.category_id = category_id
        merchant.category_from = txn.occurred_on if scope is CategoryScope.FUTURE else None
        categorise(session, others)
    session.flush()
    return sum(1 for t in others if t.category_id != before[t.id])


def majority[T](values: Iterable[T]) -> T | None:
    """Most common value; None on a tie or no values."""
    top = Counter(values).most_common(2)
    if not top or (len(top) == 2 and top[0][1] == top[1][1]):
        return None
    return top[0][0]
