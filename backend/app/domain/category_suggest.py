"""Pilot: suggest a category for an uncategorised transaction from merchants you have already labelled.

A text-match baseline (no model): each labelled merchant is a set of words from its name, UPI id and
descriptions; an unlabelled merchant takes the category its most similar labelled merchants agree on. Each
merchant is one vote however many transactions it has. Weak or split matches give no suggestion.
Nothing here writes to the ledger; `evaluate` measures whether suggestions would be worth showing.
"""

import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import CategorySource
from app.db.models import CashTransaction, Category, Merchant
from app.domain.categorize import majority

# Labels a person chose: directly, through the FinCoach import, or as a merchant's remembered category.
HUMAN = (CategorySource.USER, CategorySource.IMPORT, CategorySource.MERCHANT)
NEIGHBOURS = 5
AGREEMENT = 0.6  # share of the neighbours' weight the suggested category needs
THRESHOLDS = (0.2, 0.3, 0.4, 0.5, 0.6)  # minimum similarity of the best match, tried by `evaluate`
_STOP = frozenset(
    {"upi", "ref", "txn", "neft", "imps", "rtgs", "the", "and", "for", "from", "via", "pvt", "ltd"}
)


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in _STOP}


@dataclass(frozen=True, slots=True)
class Suggestion:
    category_id: int
    score: float  # similarity of the best agreeing match, 0..1


class Matcher:
    """Cosine similarity of IDF-weighted word sets against the labelled merchants."""

    def __init__(self, texts: Mapping[int, set[str]], labels: Mapping[int, int]) -> None:
        df = Counter(w for ws in texts.values() for w in ws)
        self._idf = {w: math.log((1 + len(texts)) / (1 + n)) + 1 for w, n in df.items()}
        self._labels = labels
        self._vectors = {m: self._vector(texts[m]) for m in labels if texts.get(m)}
        self._index: defaultdict[str, list[int]] = defaultdict(list)
        for m, vector in self._vectors.items():
            for w in vector:
                self._index[w].append(m)

    def _vector(self, ws: set[str]) -> dict[str, float]:
        weights = {w: self._idf.get(w, 0.0) for w in ws}
        norm = math.sqrt(sum(v * v for v in weights.values()))
        return {w: v / norm for w, v in weights.items()} if norm else {}

    def suggest(self, ws: set[str], *, min_score: float, exclude: int | None = None) -> Suggestion | None:
        """The category for a merchant with words `ws`; `exclude` leaves out a merchant (when evaluating)."""
        query = self._vector(ws)
        scores: defaultdict[int, float] = defaultdict(float)
        for w, v in query.items():
            for m in self._index.get(w, ()):
                if m != exclude:
                    scores[m] += v * self._vectors[m][w]
        top = sorted(scores.items(), key=lambda s: -s[1])[:NEIGHBOURS]
        if not top or top[0][1] < min_score:
            return None
        votes: defaultdict[int, float] = defaultdict(float)
        for m, score in top:
            votes[self._labels[m]] += score
        category, weight = max(votes.items(), key=lambda v: v[1])
        if weight < AGREEMENT * sum(votes.values()):
            return None
        best = max(score for m, score in top if self._labels[m] == category)
        return Suggestion(category, best) if best >= min_score else None


def merchant_texts(session: Session, merchant_ids: Iterable[int] | None = None) -> dict[int, set[str]]:
    """Words of each merchant: display name, key (UPI id or name) and its transactions' descriptions."""
    merchants = select(Merchant.id, Merchant.merchant_key, Merchant.display_name)
    descriptions = (
        select(CashTransaction.merchant_id, CashTransaction.description)
        .where(CashTransaction.merchant_id.isnot(None), CashTransaction.deleted_at.is_(None))
        .distinct()
    )
    if merchant_ids is not None:
        ids = set(merchant_ids)
        merchants = merchants.where(Merchant.id.in_(ids))
        descriptions = descriptions.where(CashTransaction.merchant_id.in_(ids))
    texts = {m: words(f"{key.split(':', 1)[-1]} {name}") for m, key, name in session.execute(merchants)}
    for m, description in session.execute(descriptions):
        if m in texts:
            texts[m] |= words(description)
    return texts


def merchant_labels(session: Session) -> dict[int, int]:
    """Each merchant's category by majority of its human-labelled transactions; ties are left out."""
    rows = session.execute(
        select(CashTransaction.merchant_id, CashTransaction.category_id).where(
            CashTransaction.deleted_at.is_(None),
            CashTransaction.merchant_id.isnot(None),
            CashTransaction.category_id.isnot(None),
            CashTransaction.category_source.in_(HUMAN),
        )
    )
    by_merchant: defaultdict[int, list[int]] = defaultdict(list)
    for merchant_id, category_id in rows:
        if merchant_id is not None and category_id is not None:  # always, by the query; narrows the types
            by_merchant[merchant_id].append(category_id)
    return {m: c for m, cats in by_merchant.items() if (c := majority(cats)) is not None}


@dataclass(frozen=True, slots=True)
class ThresholdResult:
    min_score: float
    suggested: int  # held-out merchants that got a suggestion
    correct: int
    eligible_rows_covered: int  # uncategorised transactions that would get a suggestion

    @property
    def precision(self) -> float | None:
        return self.correct / self.suggested if self.suggested else None


@dataclass(frozen=True, slots=True)
class Evaluation:
    labelled_merchants: int
    eligible_rows: int  # uncategorised, not a transfer, not deleted or excluded
    eligible_merchants: int  # their distinct merchants (rows without one cannot be matched)
    results: list[ThresholdResult]
    confusions: list[tuple[str, str, int]]  # (labelled, suggested, merchants) at the middle threshold


def evaluate(session: Session) -> Evaluation:
    """Hold out each labelled merchant in turn and suggest its category from the others (so a merchant is
    never matched with itself), at each threshold in `THRESHOLDS`. Coverage of today's uncategorised rows
    is counted against all labelled merchants; those rows have no answer to check precision against."""
    labels = merchant_labels(session)
    eligible = session.execute(
        select(CashTransaction.merchant_id).where(
            CashTransaction.deleted_at.is_(None),
            CashTransaction.category_source.is_(None),
            CashTransaction.counter_account_id.is_(None),
            CashTransaction.exclude_from_reports.is_(False),
        )
    ).all()
    rows_by_merchant = Counter(m for (m,) in eligible if m is not None)
    texts = merchant_texts(session, labels.keys() | rows_by_merchant.keys())
    matcher = Matcher(texts, labels)
    names = {category_id: name for category_id, name in session.execute(select(Category.id, Category.name))}

    results = []
    confusions: Counter[tuple[str, str]] = Counter()
    middle = THRESHOLDS[len(THRESHOLDS) // 2]
    for min_score in THRESHOLDS:
        suggested = correct = 0
        for m, truth in labels.items():
            s = matcher.suggest(texts.get(m, set()), min_score=min_score, exclude=m)
            if s is None:
                continue
            suggested += 1
            correct += s.category_id == truth
            if min_score == middle and s.category_id != truth:
                confusions[(names[truth], names[s.category_id])] += 1
        covered = sum(
            n
            for m, n in rows_by_merchant.items()
            if matcher.suggest(texts.get(m, set()), min_score=min_score) is not None
        )
        results.append(ThresholdResult(min_score, suggested, correct, covered))
    return Evaluation(
        labelled_merchants=len(labels),
        eligible_rows=len(eligible),
        eligible_merchants=len(rows_by_merchant),
        results=results,
        confusions=[(a, b, n) for (a, b), n in confusions.most_common(10)],
    )
