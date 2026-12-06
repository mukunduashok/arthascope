"""Drive backups: retention, the worker cycle, restore preparation and who may call what (synthetic)."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.backup import job, state
from app.backup.drive import RemoteBackup, backup_name, created_from_name
from app.backup.restore import RestoreError, RestoreSessions, check_schema, prepare
from app.backup.retention import to_delete
from app.core.config import Settings, get_settings
from app.core.crypto import Cipher, generate_key
from app.db.session import get_session
from app.domain import auth
from app.main import app
from tests.conftest import TEST_KEY

NOW = datetime(2026, 12, 6, 3, 0, tzinfo=UTC)


class FakeDrive:
    def __init__(self, existing: list[datetime] | None = None) -> None:
        self.files: dict[str, tuple[RemoteBackup, bytes]] = {}
        self.fail_upload = False
        self.corrupt_download = False
        for number, created in enumerate(existing or []):
            self.files[f"old{number}"] = (
                RemoteBackup(f"old{number}", backup_name(created), created, 1, "0010"),
                b"x",
            )

    def list_backups(self) -> list[RemoteBackup]:
        return [backup for backup, _ in self.files.values()]

    def upload(self, name: str, data: bytes, *, schema: str, plain_sha256: str) -> RemoteBackup:
        if self.fail_upload:
            raise ConnectionError("network down")
        created = created_from_name(name)
        assert created is not None
        backup = RemoteBackup(f"id{len(self.files)}", name, created, len(data), schema)
        self.files[backup.id] = (backup, data)
        return backup

    def download(self, backup_id: str) -> bytes:
        return b"not what was uploaded" if self.corrupt_download else self.files[backup_id][1]

    def delete(self, backup_id: str) -> None:
        del self.files[backup_id]


def days_ago(n: int, hour: int = 3) -> datetime:
    return (NOW - timedelta(days=n)).replace(hour=hour)


def test_retention_keeps_the_newest_of_recent_days_weeks_and_months() -> None:
    backups = [(f"d{n}", days_ago(n)) for n in range(0, 40)]  # one a day for 40 days
    backups += [("same-day-older", days_ago(0, hour=1)), ("same-day-oldest", days_ago(0, hour=0))]
    backups += [
        ("july-new", datetime(2026, 7, 20, tzinfo=UTC)),
        ("july-old", datetime(2026, 7, 2, tzinfo=UTC)),
    ]
    backups += [("march", datetime(2026, 3, 20, tzinfo=UTC)), ("ancient", datetime(2024, 1, 5, tzinfo=UTC))]

    dropped = set(to_delete(backups))

    assert {f"d{n}" for n in range(7)}.isdisjoint(dropped)  # the last 7 days
    assert {"same-day-older", "same-day-oldest"} <= dropped  # older backups of a day that has a newer one
    assert "july-new" not in dropped  # the newest of the oldest month in the window
    assert {"july-old", "march", "ancient"} <= dropped  # same month, and outside the 6 months
    # Beyond a week, each of the last 4 weeks and 6 months keeps one: far fewer than 40 remain.
    assert len(backups) - len(dropped) < 20


def test_retention_always_keeps_the_newest_backup() -> None:
    assert to_delete([("only", NOW)]) == []
    assert to_delete([]) == []


def make_settings(tmp_path: Path) -> Settings:
    return Settings(encryption_key=SecretStr(TEST_KEY), database_url="x", backup_dir=tmp_path)


@pytest.fixture(autouse=True)
def alembic_version(engine: Engine) -> Iterator[None]:
    """The test schema is built from the models, so the table Alembic keeps its revision in is added here."""
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS alembic_version (version_num varchar(32) NOT NULL)"))
        conn.execute(text("DELETE FROM alembic_version"))
        conn.execute(text("INSERT INTO alembic_version VALUES ('0010')"))
    yield
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE alembic_version"))


@pytest.fixture
def connected(session_factory: sessionmaker[Session], cipher: Cipher) -> None:
    with session_factory() as session:
        state.save_connection(session, cipher, "owner@example.test", "refresh-token")
        session.commit()


def cycle(
    session_factory: sessionmaker[Session], tmp_path: Path, store: FakeDrive, when: datetime = NOW
) -> state.Status:
    job.run_cycle(session_factory, make_settings(tmp_path), store_factory=lambda _creds: store, now=when)
    with session_factory() as session:
        return state.load_status(session)


def put_dump(tmp_path: Path, content: bytes = b"PGDMP-contents") -> Path:
    (tmp_path / "pending").mkdir(exist_ok=True)
    path = tmp_path / "pending" / "arthascope-20261206-030000.dump"
    path.write_bytes(content)
    return path


def test_nothing_happens_until_drive_is_connected(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    cycle(session_factory, tmp_path, FakeDrive())
    assert not (tmp_path / "request").exists()


@pytest.mark.usefixtures("connected")
def test_a_dump_is_requested_when_none_succeeded_in_a_day(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    cycle(session_factory, tmp_path, FakeDrive())
    assert (tmp_path / "request").exists()

    (tmp_path / "request").unlink()
    with session_factory() as session:
        state.save_status(session, state.Status(last_success_at=(NOW - timedelta(hours=3)).isoformat()))
        session.commit()
    cycle(session_factory, tmp_path, FakeDrive())
    assert not (tmp_path / "request").exists()  # backed up 3 hours ago: not due


@pytest.mark.usefixtures("connected")
def test_a_pending_dump_is_encrypted_uploaded_checked_and_old_backups_pruned(
    session_factory: sessionmaker[Session], tmp_path: Path, cipher: Cipher
) -> None:
    dump = put_dump(tmp_path, b"PGDMP-secret-rows")
    store = FakeDrive(existing=[days_ago(n) for n in range(1, 30)] + [datetime(2024, 1, 5, tzinfo=UTC)])
    before = len(store.files)

    status = cycle(session_factory, tmp_path, store)

    uploaded = next(data for backup, data in store.files.values() if backup.id.startswith("id"))
    assert b"secret-rows" not in uploaded  # nothing readable leaves the machine
    assert cipher.decrypt_bytes(uploaded) == b"PGDMP-secret-rows"
    assert not dump.exists()
    assert (status.last_error, status.last_success_at) == (None, NOW.isoformat(timespec="seconds"))
    assert len(store.files) < before  # the old ones were pruned, the new one kept
    assert status.kept == len(store.files)
    assert status.newest == max((b for b, _ in store.files.values()), key=lambda b: b.created).name


@pytest.mark.usefixtures("connected")
def test_a_failed_upload_keeps_the_dump_and_waits_before_trying_again(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    dump = put_dump(tmp_path)
    store = FakeDrive()
    store.fail_upload = True

    status = cycle(session_factory, tmp_path, store)
    assert (status.last_error, dump.exists()) == ("ConnectionError", True)

    store.fail_upload = False
    cycle(session_factory, tmp_path, store, NOW + timedelta(minutes=5))
    assert dump.exists()  # backing off

    status = cycle(session_factory, tmp_path, store, NOW + timedelta(minutes=20))
    assert (status.last_error, dump.exists()) == (None, False)


@pytest.mark.usefixtures("connected")
def test_an_upload_that_cannot_be_read_back_is_discarded(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    put_dump(tmp_path)
    store = FakeDrive()
    store.corrupt_download = True

    status = cycle(session_factory, tmp_path, store)

    assert status.last_error == "BackupNotRestorable"
    assert store.files == {}


@pytest.mark.usefixtures("connected")
def test_a_failed_dump_is_reported(session_factory: sessionmaker[Session], tmp_path: Path) -> None:
    (tmp_path / "dump-error").write_text("x")
    status = cycle(session_factory, tmp_path, FakeDrive())
    assert status.last_error == "DumpFailed"
    assert not (tmp_path / "dump-error").exists()


def remote(schema: str = "0010") -> RemoteBackup:
    return RemoteBackup("b1", "arthascope-20261206-030000.dump.enc", NOW, 1, schema)


def drive_with(cipher: Cipher, dump: bytes) -> FakeDrive:
    store = FakeDrive()
    store.files["b1"] = (remote(), cipher.encrypt_bytes(dump))
    return store


def test_prepare_leaves_the_decrypted_dump_for_the_restore_service(tmp_path: Path, cipher: Cipher) -> None:
    prepare(drive_with(cipher, b"PGDMP-rows"), cipher, remote(), tmp_path, "0010")

    target = tmp_path / "restore" / "incoming.dump"
    assert target.read_bytes() == b"PGDMP-rows"
    assert target.stat().st_mode & 0o077 == 0  # only the owner of the file can read it


def test_prepare_refuses_a_wrong_key_a_non_dump_and_a_newer_backup(tmp_path: Path, cipher: Cipher) -> None:
    other_key = Cipher(generate_key())
    with pytest.raises(RestoreError, match="ARTHASCOPE_ENCRYPTION_KEY"):
        prepare(drive_with(other_key, b"PGDMP-rows"), cipher, remote(), tmp_path, "0010")
    with pytest.raises(RestoreError, match="not a database dump"):
        prepare(drive_with(cipher, b"hello"), cipher, remote(), tmp_path, "0010")
    with pytest.raises(RestoreError, match="newer version"):
        prepare(drive_with(cipher, b"PGDMP-rows"), cipher, remote("0011"), tmp_path, "0010")
    assert not (tmp_path / "restore" / "incoming.dump").exists()


def test_an_older_backup_is_accepted_and_a_newer_one_is_not() -> None:
    check_schema("0008", "0010")
    check_schema("0010", "0010")
    with pytest.raises(RestoreError):
        check_schema("0011", "0010")


def test_restore_sign_ins_are_kept_briefly(monkeypatch: pytest.MonkeyPatch) -> None:
    sessions = RestoreSessions()
    marker = object()
    key = sessions.add(marker)  # type: ignore[arg-type]
    assert sessions.get(key) is marker
    assert sessions.get("unknown") is None
    monkeypatch.setattr("app.backup.restore.time.monotonic", lambda: 10**9)
    assert sessions.get(key) is None


def test_the_drive_redirect_uri_shares_the_gmail_host() -> None:
    settings = Settings(
        encryption_key=SecretStr("k"),
        database_url="x",
        google_redirect_uri="https://arthascope.lan:8443/api/gmail/callback",
    )
    assert settings.drive_redirect_uri == "https://arthascope.lan:8443/api/backup/callback"


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_session, None)


def test_restore_is_offered_only_before_a_pin_is_set(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    assert client.get("/api/backup/restore/status").json()["available"] is True

    with session_factory() as session:
        auth.set_pin(session, "123456")
        session.commit()

    assert client.get("/api/backup/restore/status").json()["available"] is False
    assert client.get("/api/backup/restore/backups", params={"key": "x"}).status_code == 409
    prepare_body = {"session": "x", "backup_id": "y"}
    assert client.post("/api/backup/restore/prepare", json=prepare_body).status_code == 409


def test_the_google_return_is_checked_for_who_may_complete_it(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    assert client.get("/api/backup/callback", params={"state": "forged", "code": "c"}).status_code == 400

    oauth = app.state.oauth
    backup_state = parse_qs(urlparse(oauth.authorization_url(purpose="backup")).query)["state"][0]
    # Connecting a backup account needs the owner's real login, not the test override.
    assert client.get("/api/backup/callback", params={"state": backup_state, "code": "c"}).status_code == 401

    restore_state = parse_qs(urlparse(oauth.authorization_url(purpose="restore", offline=False)).query)[
        "state"
    ][0]
    with session_factory() as session:
        auth.set_pin(session, "123456")
        session.commit()
    assert client.get("/api/backup/callback", params={"state": restore_state, "code": "c"}).status_code == 409


def test_a_restore_sign_in_asks_for_no_refresh_token_and_is_known_by_its_purpose(client: TestClient) -> None:
    oauth = app.state.oauth
    url = oauth.authorization_url(purpose="restore", offline=False, scopes=["openid"])
    params = parse_qs(urlparse(url).query)
    assert params["access_type"] == ["online"]
    assert oauth.purpose_of(params["state"][0]) == "restore"
    assert oauth.purpose_of("unknown") is None


def test_run_now_needs_a_connection_and_a_running_backup_service(
    client: TestClient,
    session_factory: sessionmaker[Session],
    cipher: Cipher,
    tmp_path: Path,
) -> None:
    assert client.post("/api/backup/run").status_code == 409
    status = client.get("/api/backup/status").json()
    assert (status["connected"], status["warning"]) == (False, None)

    with session_factory() as session:
        state.save_connection(session, cipher, "owner@example.test", "refresh-token")
        session.commit()
    try:
        app.dependency_overrides[get_settings] = lambda: make_settings(tmp_path / "missing" / "deeper")
        assert client.post("/api/backup/run").status_code == 503

        app.dependency_overrides[get_settings] = lambda: make_settings(tmp_path)
        assert client.post("/api/backup/run").status_code == 202
        assert client.get("/api/backup/status").json()["requested"] is True
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_a_failing_or_stale_backup_raises_a_warning(
    client: TestClient, session_factory: sessionmaker[Session], cipher: Cipher
) -> None:
    with session_factory() as session:
        state.save_connection(session, cipher, "owner@example.test", "refresh-token")
        state.save_status(
            session, state.Status(last_success_at=(datetime.now(UTC) - timedelta(days=3)).isoformat())
        )
        session.commit()
    assert "2 days" in client.get("/api/backup/status").json()["warning"]

    with session_factory() as session:
        state.save_status(session, state.Status(last_error="DriveAccessExpired"))
        session.commit()
    assert "Connect Drive again" in client.get("/api/backup/status").json()["warning"]

    assert client.delete("/api/backup/connection").status_code == 204
    assert client.get("/api/backup/status").json()["connected"] is False


def test_a_decrypted_dump_left_from_a_skipped_restore_is_removed_once_a_pin_exists(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    leftover = tmp_path / "restore" / "incoming.dump"
    leftover.parent.mkdir()
    leftover.write_bytes(b"PGDMP-rows")

    cycle(session_factory, tmp_path, FakeDrive())
    assert leftover.exists()  # fresh install: the owner may still be choosing

    with session_factory() as session:
        auth.set_pin(session, "123456")
        session.commit()
    cycle(session_factory, tmp_path, FakeDrive())
    assert not leftover.exists()
