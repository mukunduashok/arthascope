from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from google.auth.exceptions import RefreshError
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.crypto import Cipher
from app.db import locks
from app.db.models import EmailSource, GmailAccount, PdfPassword
from app.db.session import get_session
from app.gmail import jobs
from app.gmail.oauth import save_account
from app.main import app
from tests.conftest import TEST_KEY, FakeGmail, make_email


@pytest.fixture
def settings() -> Settings:
    return Settings(encryption_key=SecretStr(TEST_KEY))


@pytest.fixture
def api(session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    monkeypatch.setattr("app.api.gmail.jobs.run_reprocess", lambda *a, **k: None)
    app.dependency_overrides[get_session] = override
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def add_source(session: Session) -> None:
    session.add(
        EmailSource(
            name="cams_cas",
            senders=["*@camsonline.com"],
            extra_query="",
            parser="not-built-yet",
            enabled=True,
        )
    )
    session.commit()


# --- jobs --------------------------------------------------------------------------------------


def test_revoked_account_needs_reconnect_while_other_accounts_keep_syncing(
    session_factory: sessionmaker[Session],
    session: Session,
    cipher: Cipher,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    add_source(session)
    save_account(session, cipher, "revoked@gmail.com", "bad-token")
    save_account(session, cipher, "ok@gmail.com", "good-token")
    session.commit()

    class Revoked(FakeGmail):
        def list_message_ids(self, query: str) -> list[str]:
            raise RefreshError("invalid_grant")

    clients = {"bad-token": Revoked([]), "good-token": FakeGmail([make_email("m1")])}
    monkeypatch.setattr(jobs, "GmailApiClient", lambda creds: clients[creds.refresh_token])

    result = jobs.run_sync(session_factory, settings)

    assert result == {"ok@gmail.com": {"cams_cas": {"pending": 1}}}
    session.expire_all()
    statuses = dict(session.execute(select(GmailAccount.email, GmailAccount.status)).all())
    assert statuses == {"revoked@gmail.com": "needs_reconnect", "ok@gmail.com": "active"}

    # Reconnecting the same Gmail reactivates it instead of adding a duplicate.
    save_account(session, cipher, "revoked@gmail.com", "new-token")
    assert session.query(GmailAccount).filter_by(status="active").count() == 2


def test_no_active_account_skips_the_job(session_factory: sessionmaker[Session], settings: Settings) -> None:
    with pytest.raises(jobs.JobSkipped, match="No connected Gmail account"):
        jobs.run_sync(session_factory, settings)


def test_second_job_is_skipped_while_one_is_running(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    engine = session_factory.kw["bind"]
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": locks.GMAIL_JOBS})
        try:
            with session_factory() as session:
                assert locks.is_held(session, locks.GMAIL_JOBS)
            with pytest.raises(jobs.JobSkipped, match="already running"):
                jobs.run_sync(session_factory, settings)
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": locks.GMAIL_JOBS})
    with session_factory() as session:
        assert not locks.is_held(session, locks.GMAIL_JOBS)


def test_status_says_whether_a_sync_is_running(
    api: TestClient, session_factory: sessionmaker[Session]
) -> None:
    assert api.get("/api/gmail/status").json()["syncing"] is False
    with session_factory.kw["bind"].connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": locks.GMAIL_JOBS})
        try:
            assert api.get("/api/gmail/status").json()["syncing"] is True
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": locks.GMAIL_JOBS})


# --- API ---------------------------------------------------------------------------------------


def test_update_source_validates_and_saves(api: TestClient, session: Session) -> None:
    add_source(session)

    bad = api.put("/api/gmail/sources/cams_cas", json={"senders": ["not-an-email"]})
    assert bad.status_code == 422

    ok = api.put("/api/gmail/sources/cams_cas", json={"senders": ["*@camsonline.com", "*@kfintech.com"]})
    assert ok.status_code == 200
    assert ok.json()["senders"] == ["*@camsonline.com", "*@kfintech.com"]

    assert api.put("/api/gmail/sources/cams_cas", json={"senders": [], "enabled": True}).status_code == 422
    assert api.put("/api/gmail/sources/nope", json={"enabled": False}).status_code == 404


def test_passwords_are_stored_encrypted_per_label_and_never_returned(
    api: TestClient, session: Session, cipher: Cipher
) -> None:
    add_source(session)

    assert (
        api.put("/api/gmail/passwords/cams_cas", json={"label": "Me", "password": "Secret#1"}).status_code
        == 202
    )
    assert (
        api.put("/api/gmail/passwords/cams_cas", json={"label": "Me", "password": "Secret#2"}).status_code
        == 202
    )
    assert (
        api.put("/api/gmail/passwords/cams_cas", json={"label": "Spouse", "password": "Other#1"}).status_code
        == 202
    )
    assert api.put("/api/gmail/passwords/nope", json={"label": "Me", "password": "x"}).status_code == 404

    stored = {p.label: cipher.decrypt(p.password_enc) for p in session.scalars(select(PdfPassword))}
    assert stored == {"Me": "Secret#2", "Spouse": "Other#1"}
    listed = api.get("/api/gmail/passwords").json()
    assert [(p["source"], p["label"]) for p in listed] == [("cams_cas", "Me"), ("cams_cas", "Spouse")]
    status = api.get("/api/gmail/status").json()
    assert status["sources"][0]["has_password"] is True
    assert "Secret" not in str(listed) + str(status)

    assert api.delete(f"/api/gmail/passwords/{listed[0]['id']}").status_code == 204
    assert [p["label"] for p in api.get("/api/gmail/passwords").json()] == ["Spouse"]


def test_status_lists_accounts_and_disconnect_removes_one(
    api: TestClient, session: Session, cipher: Cipher
) -> None:
    a = save_account(session, cipher, "a@gmail.com", "t1")
    save_account(session, cipher, "b@gmail.com", "t2")
    session.commit()
    assert [x["email"] for x in api.get("/api/gmail/status").json()["accounts"]] == [
        "a@gmail.com",
        "b@gmail.com",
    ]
    assert api.delete(f"/api/gmail/accounts/{a.id}").status_code == 204
    assert [x["email"] for x in api.get("/api/gmail/status").json()["accounts"]] == ["b@gmail.com"]
    assert api.delete(f"/api/gmail/accounts/{a.id}").status_code == 404
