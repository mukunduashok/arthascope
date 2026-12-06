"""Passkeys (WebAuthn): fingerprint, face or device-PIN unlock registered from a signed-in browser.

The browser holds the private key and checks the person on the device; we store only the public key.
A passkey is bound to the host name it was made on (`localhost` and a Tailscale name are separate), so
register one per address you use. The host is taken from the request: it was already checked against the
allowed hosts by `core/origin.py`. Functions flush and never commit.
"""

import json
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.db.models import AuthPasskey

CHALLENGE_TTL = 120  # seconds the browser has to answer
_USER_ID = b"arthascope-owner"
# Single API process, so memory is enough (as for Google sign-in state); keyed by challenge, one per device.
_pending: dict[bytes, tuple[str, float]] = {}


class PasskeyError(Exception):
    pass


def _as_dict(text: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(text)
    return data


def _remember(challenge: bytes, kind: str) -> None:
    now = time.monotonic()
    for stale in [c for c, (_, expires) in _pending.items() if expires < now]:
        del _pending[stale]
    _pending[challenge] = (kind, now + CHALLENGE_TTL)


def _challenge_of(credential: dict[str, Any], kind: str) -> bytes:
    """The challenge the browser signed, if we issued it for this `kind` and it hasn't expired."""
    try:
        client_data = json.loads(base64url_to_bytes(credential["response"]["clientDataJSON"]))
        challenge = base64url_to_bytes(client_data["challenge"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PasskeyError("Malformed passkey response") from exc
    issued = _pending.pop(challenge, None)
    if issued is None or issued[0] != kind or issued[1] < time.monotonic():
        raise PasskeyError("The passkey request expired; try again")
    return challenge


def registration_options(session: Session, *, rp_id: str) -> dict[str, Any]:
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name="ArthaScope",
        user_id=_USER_ID,
        user_name="owner",
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[_descriptor(p) for p in list_passkeys(session)],
    )
    _remember(options.challenge, "register")
    return _as_dict(options_to_json(options))


def register(
    session: Session, credential: dict[str, Any], *, name: str, rp_id: str, origin: str
) -> AuthPasskey:
    challenge = _challenge_of(credential, "register")
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            require_user_verification=True,
        )
    except Exception as exc:
        raise PasskeyError("Could not verify the passkey") from exc
    passkey = AuthPasskey(
        credential_id=verified.credential_id,
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        name=name,
    )
    session.add(passkey)
    session.flush()
    return passkey


def login_options(session: Session, *, rp_id: str) -> dict[str, Any]:
    options = generate_authentication_options(
        rp_id=rp_id,
        user_verification=UserVerificationRequirement.REQUIRED,
        allow_credentials=[_descriptor(p) for p in list_passkeys(session)],
    )
    _remember(options.challenge, "login")
    return _as_dict(options_to_json(options))


def verify_login(session: Session, credential: dict[str, Any], *, rp_id: str, origin: str) -> None:
    challenge = _challenge_of(credential, "login")
    try:
        raw_id = base64url_to_bytes(credential["rawId"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PasskeyError("Malformed passkey response") from exc
    passkey = session.scalar(select(AuthPasskey).where(AuthPasskey.credential_id == raw_id))
    if passkey is None:
        raise PasskeyError("Unknown passkey")
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=passkey.public_key,
            credential_current_sign_count=passkey.sign_count,
            require_user_verification=True,
        )
    except Exception as exc:
        raise PasskeyError("Could not verify the passkey") from exc
    passkey.sign_count = verified.new_sign_count
    passkey.last_used_at = datetime.now(UTC)
    session.flush()


def list_passkeys(session: Session) -> list[AuthPasskey]:
    return list(session.scalars(select(AuthPasskey).order_by(AuthPasskey.id)))


def remove_passkey(session: Session, passkey_id: int) -> bool:
    passkey = session.get(AuthPasskey, passkey_id)
    if passkey is None:
        return False
    session.delete(passkey)
    session.flush()
    return True


def _descriptor(passkey: AuthPasskey) -> PublicKeyCredentialDescriptor:
    return PublicKeyCredentialDescriptor(id=passkey.credential_id)
