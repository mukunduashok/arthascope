"""Symmetric encryption for secrets stored in the database (Gmail token, PDF passwords)."""

import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken

__all__ = ["Cipher", "InvalidToken", "generate_key"]


def generate_key() -> str:
    return Fernet.generate_key().decode()


class Cipher:
    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode())
        # Separate key for fingerprints, so they never reuse the encryption key directly.
        # The "finass-" prefix predates the rename to ArthaScope; changing it would invalidate stored values.
        self._fingerprint_key = hashlib.sha256(b"finass-fingerprint:" + key.encode()).digest()

    def encrypt(self, plaintext: str) -> bytes:
        return self._fernet.encrypt(plaintext.encode())

    def decrypt(self, token: bytes) -> str:
        return self._fernet.decrypt(token).decode()

    def encrypt_bytes(self, plaintext: bytes) -> bytes:
        return self._fernet.encrypt(plaintext)

    def decrypt_bytes(self, token: bytes) -> bytes:
        return self._fernet.decrypt(token)

    def fingerprint(self, value: str) -> str:
        """Stable keyed hash, e.g. to match a PAN without storing it."""
        return hmac.new(self._fingerprint_key, value.strip().upper().encode(), hashlib.sha256).hexdigest()
