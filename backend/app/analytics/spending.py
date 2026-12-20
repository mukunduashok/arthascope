"""Income and spending reports: which transactions count where, and how transfers are told apart."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from app.db.enums import AccountKind, CategoryKind
from app.db.models import Account, CashTransaction, Category
from app.domain import transfers

Bucket = Literal["transfer", "invested", "income", "spend"]


def bucket(amount: Decimal, counter_account_id: int | None, kind: str | None) -> Bucket:
    """Where a transaction counts in income/spending reports."""
    if counter_account_id is not None or kind == CategoryKind.TRANSFER:
        return "transfer"
    if kind == CategoryKind.INVESTMENT:
        return "invested"
    if kind == CategoryKind.INCOME or (kind is None and amount > 0):
        return "income"
    return "spend"


def month_start(day: date, months_back: int = 0) -> date:
    index = day.year * 12 + day.month - 1 - months_back
    return date(index // 12, index % 12 + 1, 1)


def report_rows(
    start: date, end: date, owner_id: int | None = None
) -> Select[Decimal, int | None, int, str, CategoryKind, date]:
    """Reportable transactions in the range; with `owner_id`, only those on that person's accounts."""
    query = (
        select(
            CashTransaction.amount,
            CashTransaction.counter_account_id,
            Category.id,
            Category.name,
            Category.kind,
            CashTransaction.occurred_on,
        )
        .outerjoin(Category, CashTransaction.category_id == Category.id)
        .where(
            CashTransaction.deleted_at.is_(None),
            CashTransaction.exclude_from_reports.is_(False),
            CashTransaction.occurred_on >= start,
            CashTransaction.occurred_on < end,
        )
    )
    if owner_id is not None:
        query = query.join(Account, CashTransaction.account_id == Account.id).where(
            Account.owner_id == owner_id
        )
    return query


def transfer_rows(
    session: Session, start: date, end: date, owner_id: int | None = None
) -> list[tuple[CashTransaction, str]]:
    query = (
        select(CashTransaction, Account.kind)
        .join(Account, CashTransaction.account_id == Account.id)
        .outerjoin(Category, CashTransaction.category_id == Category.id)
        .where(
            CashTransaction.deleted_at.is_(None),
            CashTransaction.exclude_from_reports.is_(False),
            CashTransaction.occurred_on >= start,
            CashTransaction.occurred_on < end,
            or_(CashTransaction.counter_account_id.isnot(None), Category.kind == CategoryKind.TRANSFER),
        )
    )
    if owner_id is not None:
        query = query.where(Account.owner_id == owner_id)
    return [(t, kind) for t, kind in session.execute(query)]


def transfers_breakdown(session: Session, moves: list[tuple[CashTransaction, str]]) -> dict[str, Decimal]:
    """Split transfers into own-account moves, card bills and money to / from other people. A move seen
    from both sides (debit here, credit there) counts once."""
    card_ids = set(session.scalars(select(Account.id).where(Account.kind == AccountKind.CREDIT_CARD)))
    debits_by_amount: defaultdict[Decimal, list[CashTransaction]] = defaultdict(list)
    for t, _ in moves:
        if t.amount < 0:
            debits_by_amount[-t.amount].append(t)

    def second_leg(credit: CashTransaction) -> bool:
        return any(
            abs((d.occurred_on - credit.occurred_on).days) <= 2
            and d.account_id != credit.account_id
            and (credit.counter_account_id is None or d.account_id == credit.counter_account_id)
            for d in debits_by_amount.get(credit.amount, ())
        )

    out: defaultdict[str, Decimal] = defaultdict(Decimal)
    for t, account_kind in moves:
        text = f"{t.counterparty or ''} {t.description or ''}"
        is_card = (
            account_kind == AccountKind.CREDIT_CARD
            or t.counter_account_id in card_ids
            or transfers.is_card_bill(text)
        )
        if is_card or t.counter_account_id is not None:
            if t.amount > 0 and second_leg(t):
                continue
            out["card_payments" if is_card else "own_transfers"] += abs(t.amount)
        else:
            out["sent_to_others" if t.amount < 0 else "received_from_others"] += abs(t.amount)
    return dict(out)


type CategoryKey = tuple[int | None, str | None]  # (category id, name); both None when uncategorised


@dataclass
class MonthReport:
    """Amounts per category (spending as positive numbers), and money counted as neither."""

    income: defaultdict[CategoryKey, list[Decimal]] = field(default_factory=lambda: defaultdict(list))
    spend: defaultdict[CategoryKey, list[Decimal]] = field(default_factory=lambda: defaultdict(list))
    left_out: dict[str, Decimal] = field(default_factory=dict)


def month_report(session: Session, start: date, end: date, owner_id: int | None = None) -> MonthReport:
    """Income, spending and left-out money for transactions from `start` up to (not including) `end`
    (of one owner's accounts, or everyone's)."""
    report = MonthReport()
    left_out: defaultdict[str, Decimal] = defaultdict(Decimal)
    for amount, counter_account, category_id, name, kind, _day in session.execute(
        report_rows(start, end, owner_id)
    ):
        match bucket(amount, counter_account, kind):
            case "transfer":
                pass  # broken down below
            case "invested":
                left_out["invested_net"] += -amount
            case "income":
                report.income[(category_id, name)].append(amount)
            case "spend":
                report.spend[(category_id, name)].append(-amount)
    left_out |= transfers_breakdown(session, transfer_rows(session, start, end, owner_id))
    report.left_out = dict(left_out)
    return report


@dataclass(frozen=True, slots=True)
class CategoryTotal:
    category_id: int | None
    category: str | None  # None: uncategorised
    amount: Decimal
    count: int


@dataclass(frozen=True, slots=True)
class MonthSummary:
    income: Decimal
    spending: Decimal
    savings_rate_pct: Decimal | None
    spending_by_category: list[CategoryTotal]
    income_by_category: list[CategoryTotal]
    left_out: dict[str, Decimal]  # see `transfers_breakdown`, plus `invested_net`

    @property
    def net(self) -> Decimal:
        return self.income - self.spending


def savings_rate(income: Decimal, spending: Decimal) -> Decimal | None:
    """Percent of income not spent, to one decimal; None without income."""
    return ((income - spending) * 100 / income).quantize(Decimal("0.1")) if income > 0 else None


def month_summary(session: Session, month: date, owner_id: int | None = None) -> MonthSummary:
    """The report for the calendar month starting on `month`, with totals, savings rate and category lists."""
    report = month_report(session, month, month_start(month, -1), owner_id)

    def totals(groups: defaultdict[CategoryKey, list[Decimal]]) -> list[CategoryTotal]:
        out = [CategoryTotal(cid, name, sum(v, Decimal(0)), len(v)) for (cid, name), v in groups.items()]
        return sorted(out, key=lambda c: -c.amount)

    by_income, by_spend = totals(report.income), totals(report.spend)
    total_in = sum((c.amount for c in by_income), Decimal(0))
    total_out = sum((c.amount for c in by_spend), Decimal(0))
    return MonthSummary(
        total_in, total_out, savings_rate(total_in, total_out), by_spend, by_income, report.left_out
    )


def monthly_totals(
    session: Session, today: date, months: int, owner_id: int | None = None
) -> dict[date, tuple[Decimal, Decimal]]:
    """(income, spending) per month for the last `months` months, oldest first, current month last."""
    totals = {month_start(today, back): [Decimal(0), Decimal(0)] for back in range(months - 1, -1, -1)}
    rows = session.execute(report_rows(month_start(today, months - 1), month_start(today, -1), owner_id))
    for amount, counter_account, _id, _name, kind, day in rows:
        kind_of = bucket(amount, counter_account, kind)
        if kind_of == "income":
            totals[month_start(day)][0] += amount
        elif kind_of == "spend":
            totals[month_start(day)][1] -= amount
    return {m: (inc, out) for m, (inc, out) in totals.items()}


def account_month_totals(
    session: Session, month: date, owner_id: int | None = None
) -> dict[int, tuple[Decimal, Decimal]]:
    """(income, spending) per account for the calendar month starting on `month`, counted like the
    monthly summary. Accounts with nothing reportable are absent."""
    totals: defaultdict[int, list[Decimal]] = defaultdict(lambda: [Decimal(0), Decimal(0)])
    rows = session.execute(
        report_rows(month, month_start(month, -1), owner_id).add_columns(CashTransaction.account_id)
    )
    for amount, counter_account, _id, _name, kind, _day, account_id in rows:
        match bucket(amount, counter_account, kind):
            case "income":
                totals[account_id][0] += amount
            case "spend":
                totals[account_id][1] -= amount
    return {account_id: (inc, out) for account_id, (inc, out) in totals.items()}


BASELINE_MONTHS = 3


@dataclass(frozen=True, slots=True)
class CategoryChange:
    category_id: int | None
    category: str | None  # None: uncategorised
    amount: Decimal  # spent in the month
    baseline: Decimal  # monthly average over the baseline months (0 without a comparison)


@dataclass(frozen=True, slots=True)
class MonthInsight:
    """Spending in the last completed month against the average of the `BASELINE_MONTHS` before it."""

    month: date
    spending: Decimal
    baseline: Decimal | None  # None: not enough history to compare
    baseline_start: date
    categories: list[CategoryChange]  # biggest rise first


def month_insight(session: Session, today: date, owner_id: int | None = None) -> MonthInsight:
    """Counted like `month_summary`. A comparison needs a reportable transaction dated before the baseline
    months, so that none of them is a partly synced first month."""
    month = month_start(today, 1)
    baseline_start = month_start(month, BASELINE_MONTHS)
    rows = report_rows(baseline_start, month_start(month, -1), owner_id)
    current: defaultdict[CategoryKey, Decimal] = defaultdict(Decimal)
    before: defaultdict[CategoryKey, Decimal] = defaultdict(Decimal)
    for amount, counter_account, category_id, name, kind, day in session.execute(rows):
        if bucket(amount, counter_account, kind) == "spend":
            (current if day >= month else before)[(category_id, name)] -= amount

    earlier = report_rows(date.min, baseline_start, owner_id).with_only_columns(CashTransaction.id)
    if not session.scalar(select(earlier.exists())):
        categories = [CategoryChange(cid, name, v, Decimal(0)) for (cid, name), v in current.items()]
        categories.sort(key=lambda c: -c.amount)
        return MonthInsight(month, sum(current.values(), Decimal(0)), None, baseline_start, categories)

    def average(total: Decimal) -> Decimal:
        return (total / BASELINE_MONTHS).quantize(Decimal("0.01"))

    keys = current.keys() | before.keys()
    categories = [CategoryChange(k[0], k[1], current[k], average(before[k])) for k in keys]
    categories.sort(key=lambda c: (-(c.amount - c.baseline), c.category or ""))
    return MonthInsight(
        month,
        sum(current.values(), Decimal(0)),
        average(sum(before.values(), Decimal(0))),
        baseline_start,
        categories,
    )
