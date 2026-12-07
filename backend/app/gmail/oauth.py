"""Google OAuth: connect a Gmail account and load its credentials for API calls."""

import secrets
import time
from dataclasses import dataclass

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.crypto import Cipher
from app.db.models import GmailAccount, GmailAccountStatus

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105 - public endpoint, not a secret
STATE_TTL_SECONDS = 600


class OAuthStateError(Exception):
    """Callback state is unknown or expired (possible forged request, or the user took too long)."""


@dataclass(frozen=True, slots=True)
class _PendingLogin:
    code_verifier: str
    expires_at: float
    purpose: str
    scopes: list[str]
    redirect_uri: str
    offline: bool


class OAuthService:
    """Runs the OAuth web flows with state + PKCE: connecting Gmail, and the Drive backup flows.

    Pending logins are kept in memory: the API runs as a single process and a login takes
    seconds, so a restart simply means "click Connect again".
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pending: dict[str, _PendingLogin] = {}

    def _flow(
        self,
        scopes: list[str],
        redirect_uri: str,
        state: str | None = None,
        code_verifier: str | None = None,
    ) -> Flow:
        client_config = {
            "web": {
                "client_id": self._settings.google_client_id,
                "client_secret": self._settings.google_client_secret.get_secret_value(),
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": TOKEN_URI,
            }
        }
        return Flow.from_client_config(
            client_config,
            scopes=scopes,
            redirect_uri=redirect_uri,
            state=state,
            code_verifier=code_verifier,
            autogenerate_code_verifier=code_verifier is None,
        )

    def authorization_url(
        self,
        *,
        purpose: str = "gmail",
        scopes: list[str] | None = None,
        redirect_uri: str | None = None,
        offline: bool = True,
        login_hint: str | None = None,
    ) -> str:
        self._drop_expired()
        scopes = scopes or SCOPES
        redirect_uri = redirect_uri or self._settings.google_redirect_uri
        state = secrets.token_urlsafe(32)
        flow = self._flow(scopes, redirect_uri, state=state)
        extra = {"login_hint": login_hint} if login_hint else {}
        # offline + consent: always return a refresh token, even on reconnect.
        # select_account: let the user pick which account to use, instead of the one signed in.
        url, _ = flow.authorization_url(
            access_type="offline" if offline else "online", prompt="consent select_account", **extra
        )
        if flow.code_verifier is None:
            raise RuntimeError("The Google flow created no PKCE code verifier")
        self._pending[state] = _PendingLogin(
            flow.code_verifier, time.monotonic() + STATE_TTL_SECONDS, purpose, scopes, redirect_uri, offline
        )
        return str(url)

    def purpose_of(self, state: str) -> str | None:
        """What a pending login is for, without using it up; None if unknown or expired."""
        pending = self._pending.get(state)
        return pending.purpose if pending and pending.expires_at >= time.monotonic() else None

    def exchange_code(self, state: str, code: str) -> Credentials:
        pending = self._pending.pop(state, None)
        if pending is None or pending.expires_at < time.monotonic():
            raise OAuthStateError("Login link expired or invalid. Please click Connect again.")
        flow = self._flow(
            pending.scopes, pending.redirect_uri, state=state, code_verifier=pending.code_verifier
        )
        flow.fetch_token(code=code)
        creds: Credentials = flow.credentials
        if pending.offline and not creds.refresh_token:
            raise OAuthStateError("Google did not return a refresh token. Please click Connect again.")
        if not set(pending.scopes) <= set(creds.granted_scopes or creds.scopes or []):
            raise OAuthStateError("A permission that is needed was not granted.")
        return creds

    def _drop_expired(self) -> None:
        now = time.monotonic()
        self._pending = {s: p for s, p in self._pending.items() if p.expires_at >= now}


def save_account(session: Session, cipher: Cipher, email: str, refresh_token: str) -> GmailAccount:
    """Add a Gmail account, or refresh the token of one already connected (reconnect). Does not commit."""
    account = session.scalar(select(GmailAccount).where(GmailAccount.email == email))
    if account is None:
        account = GmailAccount(email=email, refresh_token_enc=b"")
        session.add(account)
    account.refresh_token_enc = cipher.encrypt(refresh_token)
    account.status = GmailAccountStatus.ACTIVE
    session.flush()
    return account


def load_credentials(account: GmailAccount, cipher: Cipher, settings: Settings) -> Credentials:
    return Credentials(
        token=None,
        refresh_token=cipher.decrypt(account.refresh_token_enc),
        token_uri=TOKEN_URI,
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret.get_secret_value(),
        scopes=SCOPES,
    )
