import base64
import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import require_login
from app.db.models import AuthSession
from app.db.session import get_session
from app.domain import auth
from app.main import app

RP_ID = "testserver"
ORIGIN = "http://testserver"


@pytest.fixture
def api(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    def override() -> Iterator[Session]:
        with session_factory() as s:
            yield s

    app.dependency_overrides.pop(require_login, None)  # the real login, unlike other API tests
    app.dependency_overrides[get_session] = override
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class SoftwareAuthenticator:
    """Stands in for a phone's fingerprint sensor: makes and signs WebAuthn responses."""

    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = b"test-credential-id"
        self.counter = 0

    def _client_data(self, kind: str, challenge: str) -> bytes:
        return json.dumps({"type": kind, "challenge": challenge, "origin": ORIGIN}).encode()

    def register(self, options: dict[str, Any]) -> dict[str, Any]:
        numbers = self.key.public_key().public_numbers()
        cose = {1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32), -3: numbers.y.to_bytes(32)}
        cred_data = bytes(16) + len(self.credential_id).to_bytes(2) + self.credential_id + cbor2.dumps(cose)
        auth_data = hashlib.sha256(RP_ID.encode()).digest() + bytes([0x45]) + bytes(4) + cred_data
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        return {
            "id": b64(self.credential_id),
            "rawId": b64(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": b64(self._client_data("webauthn.create", options["challenge"])),
                "attestationObject": b64(attestation),
            },
        }

    def login(self, options: dict[str, Any]) -> dict[str, Any]:
        self.counter += 1
        client_data = self._client_data("webauthn.get", options["challenge"])
        auth_data = hashlib.sha256(RP_ID.encode()).digest() + bytes([0x05]) + self.counter.to_bytes(4)
        signature = self.key.sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        return {
            "id": b64(self.credential_id),
            "rawId": b64(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": b64(client_data),
                "authenticatorData": b64(auth_data),
                "signature": b64(signature),
            },
        }


def test_api_needs_login_until_pin_is_set_and_entered(api: TestClient) -> None:
    assert api.get("/api/accounts").status_code == 401
    assert api.get("/api/health").status_code == 200
    assert api.get("/api/auth/status").json() == {
        "setup_required": True,
        "signed_in": False,
        "has_passkeys": False,
    }

    assert api.post("/api/auth/setup", json={"pin": "12345"}).status_code == 422
    assert api.post("/api/auth/setup", json={"pin": "123456"}).status_code == 200
    assert api.post("/api/auth/setup", json={"pin": "654321"}).status_code == 409  # not a takeover route
    assert api.get("/api/accounts").status_code == 200

    assert api.post("/api/auth/logout").status_code == 204
    assert api.get("/api/accounts").status_code == 401
    assert api.post("/api/auth/login", json={"pin": "000000"}).status_code == 401
    assert api.post("/api/auth/login", json={"pin": "123456"}).status_code == 200
    assert api.get("/api/accounts").status_code == 200
    cookie = api.cookies.get("arthascope_session")
    assert cookie and "HttpOnly" in api.post("/api/auth/login", json={"pin": "123456"}).headers["set-cookie"]


def test_wrong_pins_lock_the_login_even_for_the_right_pin(session: Session) -> None:
    auth.set_pin(session, "123456")
    now = datetime(2026, 12, 4, tzinfo=UTC)
    for _ in range(auth.FREE_ATTEMPTS):
        assert auth.check_pin(session, "000000", now=now) is False
    with pytest.raises(auth.LockedError) as locked:
        auth.check_pin(session, "123456", now=now)
    assert locked.value.retry_after == 31
    assert auth.check_pin(session, "123456", now=now + timedelta(seconds=31)) is True
    assert auth.check_pin(session, "000000", now=now) is False  # the counter restarted after a success


def test_sessions_expire_when_idle_and_changing_the_pin_signs_others_out(session: Session) -> None:
    auth.set_pin(session, "123456")
    now = datetime.now(UTC)
    old, other = auth.start_session(session), auth.start_session(session)
    assert auth.is_signed_in(session, old, now=now)
    assert not auth.is_signed_in(session, old, now=now + auth.SESSION_IDLE + timedelta(minutes=1))
    assert session.query(AuthSession).count() == 1  # the expired one is gone
    auth.end_other_sessions(session, keep_token=None)
    assert not auth.is_signed_in(session, other)
    assert not auth.is_signed_in(session, None)


def test_changing_the_pin_over_the_api_keeps_this_browser_only(api: TestClient) -> None:
    api.post("/api/auth/setup", json={"pin": "123456"})
    other = TestClient(app)
    other.post("/api/auth/login", json={"pin": "123456"})
    assert other.get("/api/accounts").status_code == 200

    assert api.post("/api/auth/pin", json={"current_pin": "111111", "new_pin": "222222"}).status_code == 401
    assert api.post("/api/auth/pin", json={"current_pin": "123456", "new_pin": "222222"}).status_code == 200
    assert api.get("/api/accounts").status_code == 200
    assert other.get("/api/accounts").status_code == 401
    assert other.post("/api/auth/login", json={"pin": "222222"}).status_code == 200


def test_passkey_registers_signs_in_and_cannot_replay_a_challenge(api: TestClient) -> None:
    assert api.post("/api/auth/passkeys/register-options").status_code == 401
    api.post("/api/auth/setup", json={"pin": "123456"})
    phone = SoftwareAuthenticator()

    options = api.post("/api/auth/passkeys/register-options").json()
    created = api.post("/api/auth/passkeys", json={"name": "Phone", "credential": phone.register(options)})
    assert created.status_code == 201
    assert [p["name"] for p in api.get("/api/auth/passkeys").json()] == ["Phone"]

    api.post("/api/auth/logout")
    login_options = api.post("/api/auth/passkeys/login-options").json()
    assertion = phone.login(login_options)
    assert api.post("/api/auth/passkeys/login", json={"credential": assertion}).status_code == 200
    assert api.get("/api/accounts").status_code == 200

    api.post("/api/auth/logout")
    replay = api.post("/api/auth/passkeys/login", json={"credential": assertion})
    assert replay.status_code == 401
    assert api.get("/api/accounts").status_code == 401

    api.post("/api/auth/login", json={"pin": "123456"})
    passkey_id = api.get("/api/auth/passkeys").json()[0]["id"]
    assert api.delete(f"/api/auth/passkeys/{passkey_id}").status_code == 204
    api.post("/api/auth/logout")
    assert api.post("/api/auth/passkeys/login-options").status_code == 404
