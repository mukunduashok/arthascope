"""Host commands: `docker compose exec api python -m app.cli <command>`.

- `reset-pin`: recovery when the PIN is forgotten. Whoever can run this already controls the database, so no
  app login is needed. It sets a new 6-digit PIN, signs every browser out and removes all passkeys.
- `evaluate-categories`: how well category suggestions would do on your labelled merchants (design 07). Read
  only; prints counts and category names, never merchants or amounts.
"""

import getpass
import sys

from sqlalchemy import delete

from app.db.models import AuthPasskey
from app.db.session import get_session_factory
from app.domain import auth, category_suggest


def reset_pin() -> int:
    pin = getpass.getpass("New 6-digit PIN: ")
    if not auth.is_valid_pin(pin):
        print("The PIN must be exactly 6 digits.", file=sys.stderr)
        return 1
    if getpass.getpass("Repeat the PIN: ") != pin:
        print("The PINs differ.", file=sys.stderr)
        return 1
    with get_session_factory()() as session:
        auth.set_pin(session, pin)
        session.execute(delete(AuthPasskey))
        session.commit()
    print("PIN reset. All browsers are signed out and passkeys removed; sign in and add them again.")
    return 0


def evaluate_categories() -> int:
    with get_session_factory()() as session:
        e = category_suggest.evaluate(session)
    print(f"Labelled merchants: {e.labelled_merchants} (each held out in turn)")
    print(f"Uncategorised rows: {e.eligible_rows} across {e.eligible_merchants} merchants")
    print(f"\n{'min score':>9}  {'suggested':>9}  {'coverage':>8}  {'precision':>9}  {'rows covered':>12}")
    for r in e.results:
        coverage = r.suggested / e.labelled_merchants if e.labelled_merchants else 0
        precision = "-" if r.precision is None else f"{r.precision:.0%}"
        rows = r.eligible_rows_covered / e.eligible_rows if e.eligible_rows else 0
        print(f"{r.min_score:>9}  {r.suggested:>9}  {coverage:>8.0%}  {precision:>9}  {rows:>12.0%}")
    if e.confusions:
        print("\nMost common mistakes (labelled -> suggested, merchants), middle threshold:")
        for labelled, suggested, n in e.confusions:
            print(f"  {labelled} -> {suggested}: {n}")
    return 0


def main(argv: list[str]) -> int:
    if argv == ["reset-pin"]:
        return reset_pin()
    if argv == ["evaluate-categories"]:
        return evaluate_categories()
    print("usage: python -m app.cli reset-pin | evaluate-categories", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
