"""What an import tells the user: one item per line of the file that matters, and totals."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from app.analytics import networth
from app.domain.groww.files import FileKind, GrowwFile

# matched: same in both. updated: differed, the file wins. added: new to the app. closed: in the app, not in
# the statement. history: an older trade stored without changing units. not_in_app / unresolved: left alone.
type Status = Literal["matched", "updated", "added", "closed", "history", "not_in_app", "unresolved"]

_MAX_ITEMS = 300
_QUIET = {"matched", "history"}  # counted, not listed


@dataclass(slots=True)
class Item:
    status: Status
    name: str
    isin: str | None = None
    day: date | None = None
    units_app: Decimal | None = None
    units_file: Decimal | None = None
    value_app: Decimal | None = None
    value_file: Decimal | None = None
    note: str = ""


@dataclass(slots=True)
class Report:
    kind: FileKind
    holder: str
    as_of: date | None
    counts: dict[str, int]
    items: list[Item]  # everything but matches and plain history, in file order
    omitted: int  # items beyond the first few hundred


def closed_item(name: str, position: networth.Position) -> Item:
    return Item(
        status="closed",
        name=name,
        units_app=position.units,
        units_file=Decimal(0),
        value_app=position.value,
        note="Not in the statement: no longer held",
    )


@dataclass(slots=True)
class Tally:
    items: list[Item] = field(default_factory=list)

    def add(self, item: Item) -> None:
        self.items.append(item)

    def report(self, f: GrowwFile) -> Report:
        shown = [i for i in self.items if i.status not in _QUIET]
        return Report(
            kind=f.kind,
            holder=f.holder,
            as_of=f.as_of,
            counts=dict(Counter(i.status for i in self.items)),
            items=shown[:_MAX_ITEMS],
            omitted=max(len(shown) - _MAX_ITEMS, 0),
        )
