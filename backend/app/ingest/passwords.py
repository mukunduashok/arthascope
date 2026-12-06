from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.crypto import Cipher
from app.db.models import PdfPassword


def passwords_for(session: Session, cipher: Cipher, source: str) -> list[str]:
    """Stored PDF passwords of an email source, oldest first (used by sync and by uploads)."""
    rows = session.scalars(select(PdfPassword).where(PdfPassword.source == source).order_by(PdfPassword.id))
    return [cipher.decrypt(r.password_enc) for r in rows]


def save_password(session: Session, cipher: Cipher, source: str, label: str, password: str) -> None:
    """Add a password for a source, or replace the one with the same label. Does not commit."""
    stmt = insert(PdfPassword).values(source=source, label=label, password_enc=cipher.encrypt(password))
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[PdfPassword.source, PdfPassword.label],
            set_={"password_enc": stmt.excluded.password_enc, "updated_at": func.now()},
        )
    )
