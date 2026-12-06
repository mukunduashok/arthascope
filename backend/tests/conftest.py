import os
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.crypto import Cipher, generate_key
from app.db.models import Base
from app.ingest.message import FetchedEmail

TEST_DB_URL = os.environ.get("ARTHASCOPE_TEST_DATABASE_URL")
TEST_KEY = generate_key()

# App settings require these; tests never talk to Google.
os.environ.setdefault("ARTHASCOPE_ENCRYPTION_KEY", TEST_KEY)
os.environ.setdefault("ARTHASCOPE_ALLOWED_HOSTS", "testserver")  # the Host header of Starlette's TestClient
os.environ.setdefault("ARTHASCOPE_DATABASE_URL", TEST_DB_URL or "postgresql+psycopg://unused/unused")


@pytest.fixture(autouse=True)
def signed_in() -> Iterator[None]:
    """API tests run signed in; tests/test_auth.py removes this override to exercise the real login."""
    from app.api.deps import require_login
    from app.main import app

    app.dependency_overrides[require_login] = lambda: None
    yield
    app.dependency_overrides.pop(require_login, None)


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    if not TEST_DB_URL:
        if os.environ.get("CI"):  # a skipped database test would look like a pass
            pytest.fail("ARTHASCOPE_TEST_DATABASE_URL must be set in CI: database tests may not be skipped")
        pytest.skip("ARTHASCOPE_TEST_DATABASE_URL not set (start Postgres: docker compose up -d db)")
    eng = create_engine(TEST_DB_URL)
    with eng.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture
def session_factory(engine: Engine) -> Iterator[sessionmaker[Session]]:
    yield sessionmaker(engine, expire_on_commit=False)
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))


@pytest.fixture
def session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as s:
        yield s


@pytest.fixture
def cipher() -> Cipher:
    return Cipher(TEST_KEY)


def make_email(gmail_id: str, *, day: int = 1, subject: str = "Alert") -> FetchedEmail:
    return FetchedEmail(
        gmail_id=gmail_id,
        received_at=datetime(2026, 11, day, tzinfo=UTC),
        sender="alerts@bank.example",
        subject=subject,
        text="Rs 100 debited",
        html="",
        sender_address="alerts@bank.example",
        auth_results="mx.google.com; dmarc=pass (p=REJECT) header.from=bank.example",
    )


class FakeGmail:
    """In-memory Gmail: every query returns all known ids; records what was asked."""

    def __init__(self, emails: list[FetchedEmail]) -> None:
        self.emails = {e.gmail_id: e for e in emails}
        self.queries: list[str] = []
        self.fetched: list[str] = []

    def list_message_ids(self, query: str) -> list[str]:
        self.queries.append(query)
        return list(self.emails)

    def fetch(self, ids: list[str]) -> list[FetchedEmail]:
        self.fetched += ids
        return [self.emails[i] for i in ids if i in self.emails]
