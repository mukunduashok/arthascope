"""Read a financial-coach CSV export (Date, Amount, Category, Merchant) into rows for
`app.domain.fincoach_import`."""

import csv
import io
from datetime import datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy.orm import Session

from app.domain import fincoach_import
from app.domain.fincoach_import import CoachRow


def import_csv(session: Session, text: str) -> dict[str, int]:
    return fincoach_import.import_rows(session, read_rows(text))


def read_rows(text: str) -> list[CoachRow]:
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        try:
            on = datetime.fromisoformat((row.get("Date") or "").strip()).date()
            amount = Decimal((row.get("Amount") or "").strip()).quantize(Decimal("0.01"))
        except ValueError, InvalidOperation:
            continue  # malformed export lines
        out.append(
            CoachRow(on, amount, (row.get("Category") or "").strip(), (row.get("Merchant") or "").strip())
        )
    return out
