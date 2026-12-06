from urllib.parse import parse_qs, urlparse

import pytest
from pydantic import SecretStr
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.crypto import Cipher
from app.db.models import GmailAccount
from app.gmail.oauth import OAuthService, OAuthStateError, save_account


def make_service() -> OAuthService:
    return OAuthService(
        Settings(
            encryption_key=SecretStr("unused"), google_client_id="cid", google_client_secret=SecretStr("cs")
        )
    )


def test_authorization_url_uses_state_pkce_offline_and_readonly_scope() -> None:
    params = parse_qs(urlparse(make_service().authorization_url()).query)

    assert params["scope"] == ["https://www.googleapis.com/auth/gmail.readonly"]
    assert params["access_type"] == ["offline"]
    assert params["code_challenge_method"] == ["S256"]
    assert len(params["state"][0]) >= 32


def test_unknown_state_is_rejected() -> None:
    service = make_service()
    service.authorization_url()
    with pytest.raises(OAuthStateError):
        service.exchange_code("forged-state", "code")


def test_save_account_encrypts_token_and_keeps_other_accounts(session: Session, cipher: Cipher) -> None:
    save_account(session, cipher, "other@gmail.com", "other-token")
    account = save_account(session, cipher, "me@gmail.com", "refresh-123")

    assert session.query(GmailAccount).count() == 2
    assert b"refresh-123" not in account.refresh_token_enc
    assert cipher.decrypt(account.refresh_token_enc) == "refresh-123"


def test_authorization_url_lets_the_user_pick_an_account() -> None:
    params = parse_qs(urlparse(make_service().authorization_url()).query)
    assert params["prompt"] == ["consent select_account"]
