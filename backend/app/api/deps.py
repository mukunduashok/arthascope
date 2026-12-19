"""Dependencies and helpers shared by the routers."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.crypto import Cipher
from app.db.session import get_session
from app.domain import auth
from app.gmail.oauth import OAuthService

SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]

SESSION_COOKIE = "arthascope_session"
MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_STATEMENT_BYTES = 20 * 1024 * 1024


def _cipher(settings: SettingsDep) -> Cipher:
    return settings.cipher


CipherDep = Annotated[Cipher, Depends(_cipher)]


def _oauth(request: Request) -> OAuthService:
    service: OAuthService = request.app.state.oauth
    return service


OAuthDep = Annotated[OAuthService, Depends(_oauth)]


def read_upload(file: UploadFile, limit: int) -> bytes:
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File too large")
    return data


def get_or_404[T](session: Session, model: type[T], key: object, what: str) -> T:
    """The row with this primary key, or a 404 "Unknown <what>"."""
    row = session.get(model, key)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown {what}")
    return row


def require_login(request: Request, session: SessionDep) -> None:
    """Router dependency: refuses (401) anyone without a live login session."""
    if not auth.is_signed_in(session, request.cookies.get(SESSION_COOKIE)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in required")
    session.commit()  # keeps the refreshed last-seen time
