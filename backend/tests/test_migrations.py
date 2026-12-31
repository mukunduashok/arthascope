"""Migrations must build the same schema as the models, from an empty database."""

import uuid
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError

from app.db.models import Base
from app.db.roles import ensure_app_role
from tests.conftest import TEST_DB_URL


@pytest.fixture
def empty_db_url(engine: Engine) -> Iterator[str]:
    assert TEST_DB_URL
    name = f"migtest_{uuid.uuid4().hex[:8]}"
    admin = create_engine(TEST_DB_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield make_url(TEST_DB_URL).set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


def test_migrations_match_models_and_downgrade_cleanly(
    empty_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARTHASCOPE_DATABASE_URL", empty_db_url)
    from app.core.config import get_settings

    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    try:
        command.upgrade(cfg, "head")
        eng = create_engine(empty_db_url)
        with eng.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
            seeded = conn.scalar(text("SELECT count(*) FROM email_source"))
        eng.dispose()
        assert diff == []
        assert seeded == 7
        command.downgrade(cfg, "base")
    finally:
        get_settings.cache_clear()


def test_app_role_can_change_rows_but_not_the_schema(engine: Engine) -> None:
    # A role of its own: roles are shared by the whole server, and the real one may be in use.
    role = f"arthascope_app_test_{uuid.uuid4().hex[:8]}"
    password = "p@ss/w:rd'%\""  # noqa: S105  (odd characters on purpose)
    with engine.begin() as conn:
        ensure_app_role(conn, "old", role_name=role)
        ensure_app_role(conn, password, role_name=role)  # a second run changes the password
    assert TEST_DB_URL
    app_url = make_url(TEST_DB_URL).set(username=role, password=password)
    app_engine = create_engine(app_url)
    try:
        with app_engine.begin() as conn:
            conn.execute(text("UPDATE email_source SET enabled = enabled"))
        with pytest.raises(ProgrammingError), app_engine.begin() as conn:
            conn.execute(text("DROP TABLE email_source"))
        with pytest.raises(ProgrammingError), app_engine.begin() as conn:
            conn.execute(text("CREATE TABLE intruder (id int)"))
    finally:
        app_engine.dispose()
        with engine.begin() as conn:
            conn.execute(text(f"DROP OWNED BY {role}"))
            conn.execute(text(f"DROP ROLE {role}"))


def test_dropped_bank_alerts_are_read_again(empty_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARTHASCOPE_DATABASE_URL", empty_db_url)
    from app.core.config import get_settings

    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    eng = create_engine(empty_db_url)
    try:
        command.upgrade(cfg, "0011")
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO gmail_account (email, refresh_token_enc, status)"
                    " VALUES ('a@x.com', 'x', 'active')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO account (kind, name, currency, details) VALUES ('savings', 'A', 'INR', '{}')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO cash_transaction (account_id, occurred_on, amount, currency, description,"
                    " source, source_ref, exclude_from_reports, locked) SELECT id, '2026-11-13', -1, 'INR',"
                    " 'x', 'gmail', '1:stored', false, false FROM account"
                )
            )
            for gmail_id in ("stored", "dropped"):
                conn.execute(
                    text(
                        "INSERT INTO processed_email (account_id, gmail_id, source, received_at, status,"
                        " parser_version) SELECT 1, :g, 'bank_alerts', now(), 'parsed', '9'"
                        " FROM gmail_account"
                    ),
                    {"g": gmail_id},
                )
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            rows = conn.execute(text("SELECT gmail_id, status, parser_version FROM processed_email")).all()
        assert sorted(tuple(r) for r in rows) == [("dropped", "pending", None), ("stored", "parsed", "9")]
    finally:
        eng.dispose()
        get_settings.cache_clear()


def test_stored_transactions_get_the_time_their_email_arrived(
    empty_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARTHASCOPE_DATABASE_URL", empty_db_url)
    from app.core.config import get_settings

    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    eng = create_engine(empty_db_url)
    # (gmail id, transaction's source, its time already stored, when the email arrived)
    cases = [
        ("same-day", "gmail", None, "2026-11-13 14:05:00+05:30"),
        ("next-day", "gmail", None, "2026-11-14 00:10:00+05:30"),  # 18:40 UTC on the 13th
        ("has-time", "gmail", "2026-11-13 09:00:00+05:30", "2026-11-13 14:05:00+05:30"),
        ("a-file", "file", None, "2026-11-13 14:05:00+05:30"),
    ]
    try:
        command.upgrade(cfg, "0014")
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO gmail_account (email, refresh_token_enc, status)"
                    " VALUES ('a@x.com', 'x', 'active')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO account (kind, name, currency, details) VALUES ('savings', 'A', 'INR', '{}')"
                )
            )
            for gmail_id, source, stored, arrived in cases:
                conn.execute(
                    text(
                        "INSERT INTO cash_transaction (account_id, occurred_on, occurred_at, amount,"
                        " currency, description, source, source_ref, exclude_from_reports, locked)"
                        " SELECT id, '2026-11-13', CAST(:stored AS timestamptz), -1, 'INR', :g, :source,"
                        " :ref, false, false FROM account"
                    ),
                    {"g": gmail_id, "source": source, "stored": stored, "ref": f"1:{gmail_id}"},
                )
                conn.execute(
                    text(
                        "INSERT INTO processed_email (account_id, gmail_id, source, received_at, status)"
                        " SELECT id, :g, 'bank_alerts', CAST(:arrived AS timestamptz), 'parsed'"
                        " FROM gmail_account"
                    ),
                    {"g": gmail_id, "arrived": arrived},
                )
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            conn.execute(text("SET TIME ZONE 'Asia/Kolkata'"))
            times = {
                name: time
                for name, time in conn.execute(
                    text("SELECT description, to_char(occurred_at, 'HH24:MI') FROM cash_transaction")
                )
            }
        assert times == {"same-day": "14:05", "next-day": None, "has-time": "09:00", "a-file": None}
    finally:
        eng.dispose()
        get_settings.cache_clear()


def test_the_default_sbi_sender_becomes_the_whole_domain(
    empty_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARTHASCOPE_DATABASE_URL", empty_db_url)
    from app.core.config import get_settings

    get_settings.cache_clear()
    cfg = Config("alembic.ini")
    eng = create_engine(empty_db_url)
    one, every = "cbsalerts.sbi@alerts.sbi.bank.in", "*@alerts.sbi.bank.in"

    def sbi_senders() -> list[str]:
        with eng.connect() as conn:
            senders = conn.scalar(text("SELECT senders FROM email_source WHERE name = 'bank_alerts'"))
        return [s for s in senders if s.endswith("@alerts.sbi.bank.in")]

    try:
        command.upgrade(cfg, "0015")
        assert sbi_senders() == [one]
        command.upgrade(cfg, "head")
        assert sbi_senders() == [every]
        command.downgrade(cfg, "0015")
        with eng.begin() as conn:  # a sender list edited on the Data page is left alone
            conn.execute(
                text("UPDATE email_source SET senders = array_remove(senders, :s) WHERE name = :name"),
                {"s": one, "name": "bank_alerts"},
            )
        command.upgrade(cfg, "head")
        assert sbi_senders() == []
    finally:
        eng.dispose()
        get_settings.cache_clear()
