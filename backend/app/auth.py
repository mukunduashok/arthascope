"""Recovery from the host when the PIN is forgotten: `docker compose exec api python -m app.auth reset-pin`.

Whoever can run this already controls the database, so no app login is needed. It sets a new 6-digit
PIN, signs every browser out and removes all passkeys.
"""

import getpass
import sys

from sqlalchemy import delete

from app.db.models import AuthPasskey
from app.db.session import get_session_factory
from app.domain import auth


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


def main(argv: list[str]) -> int:
    if argv == ["reset-pin"]:
        return reset_pin()
    print("usage: python -m app.auth reset-pin", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
