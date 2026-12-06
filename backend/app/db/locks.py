"""PostgreSQL advisory locks: one mechanism to keep API and worker from running the same job twice."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

GMAIL_JOBS = 0x6D61_696C  # arbitrary constants: "mail", "valu"
VALUATIONS = 0x76616C75


def xact_lock(session: Session, key: int, *, wait: bool = True) -> bool:
    """Hold `key` until the session's transaction ends. With `wait=False`, False means someone else has it."""
    if wait:
        session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})
        return True
    return bool(session.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": key}))


def is_held(session: Session, key: int) -> bool:
    """Whether any connection to this database holds the session-level advisory lock `key` (not taking it)."""
    return bool(
        session.scalar(
            text(
                """SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted
                   AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
                   AND classid = CAST(:hi AS oid) AND objid = CAST(:lo AS oid) AND objsubid = 1)"""
            ),
            {"hi": key >> 32, "lo": key & 0xFFFF_FFFF},
        )
    )


@contextmanager
def session_lock(session: Session, key: int) -> Iterator[bool]:
    """Hold `key` for the block, on a dedicated connection so the session's commits don't release it.
    Yields False (without waiting) when someone else has it."""
    engine = session.get_bind()
    if not isinstance(engine, Engine):
        raise TypeError("Advisory locks need a session bound to an engine")
    with engine.connect() as conn:
        got = bool(conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}))
        try:
            yield got
        finally:
            if got:
                conn.scalar(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
