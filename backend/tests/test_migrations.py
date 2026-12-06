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
        assert seeded == 6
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
