"""Drive backups: connect, status, "back up now", and the first-run restore (design 12)."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from google.auth.exceptions import RefreshError
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE, CipherDep, SessionDep, SettingsDep
from app.backup import state
from app.backup.drive import SCOPES, GoogleDriveStore, account_email
from app.backup.job import REQUEST
from app.backup.restore import RestoreError, RestoreSessions, prepare
from app.backup.schema import code_head
from app.db.models import GmailAccount
from app.domain import auth
from app.gmail.oauth import OAuthService, OAuthStateError

log = logging.getLogger(__name__)
WARN_AFTER = timedelta(days=2)

# Needs the owner's login: everything except the Google redirect and the restore on a fresh install.
router = APIRouter(prefix="/api/backup", tags=["backup"])
public = APIRouter(prefix="/api/backup", tags=["backup"])


def _oauth(request: Request) -> OAuthService:
    service: OAuthService = request.app.state.oauth
    return service


def _restore_sessions(request: Request) -> RestoreSessions:
    sessions: RestoreSessions = request.app.state.restore_sessions
    return sessions


OAuthDep = Annotated[OAuthService, Depends(_oauth)]
RestoreSessionsDep = Annotated[RestoreSessions, Depends(_restore_sessions)]


class BackupStatusOut(BaseModel):
    connected: bool
    email: str | None
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    last_error: str | None
    kept: int  # backups in Drive after the last run
    newest: str | None
    requested: bool  # a dump has been asked for and not yet made
    warning: str | None  # set when the owner should look: failing, or no backup for 2 days
    redirect_uri: str  # to be registered in the Google Cloud OAuth client


class RestoreStatusOut(BaseModel):
    available: bool  # only on a fresh install: no PIN set yet
    google_configured: bool


class RestoreBackupOut(BaseModel):
    id: str
    name: str
    created: datetime
    size: int


class RestorePrepareIn(BaseModel):
    session: str
    backup_id: str


class RestorePrepareOut(BaseModel):
    command: str


def _parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


@router.get("/status")
def get_status(session: SessionDep, settings: SettingsDep) -> BackupStatusOut:
    connection = state.load_connection(session)
    saved = state.load_status(session)
    last_success = _parse(saved.last_success_at)
    warning = None
    if connection is not None:
        if saved.last_error:
            warning = _ERROR_TEXT.get(saved.last_error, f"The last backup failed ({saved.last_error}).")
        elif last_success is not None and datetime.now(UTC) - last_success > WARN_AFTER:
            warning = "No backup has succeeded for more than 2 days."
    return BackupStatusOut(
        connected=connection is not None,
        email=connection.email if connection else None,
        last_attempt_at=_parse(saved.last_attempt_at),
        last_success_at=last_success,
        last_error=saved.last_error,
        kept=saved.kept,
        newest=saved.newest,
        requested=(settings.backup_dir / REQUEST).exists(),
        warning=warning,
        redirect_uri=settings.drive_redirect_uri,
    )


_ERROR_TEXT = {
    "DriveAccessExpired": "Google no longer allows access to Drive (the 7-day Testing limit, or access was "
    "revoked). Connect Drive again.",
    "DumpFailed": "The database dump failed. Check the `backup` container's log.",
    "BackupTooLarge": "The database dump is too large to upload.",
    "BackupNotRestorable": "An uploaded backup could not be read back, so it was discarded.",
}


@router.get("/connect")
def connect(session: SessionDep, oauth: OAuthDep, settings: SettingsDep) -> RedirectResponse:
    """Sign in to the Google account that should hold the backups; the first Gmail account is suggested."""
    first = session.scalar(select(GmailAccount.email).order_by(GmailAccount.id).limit(1))
    return RedirectResponse(
        oauth.authorization_url(
            purpose="backup", scopes=SCOPES, redirect_uri=settings.drive_redirect_uri, login_hint=first
        )
    )


@router.delete("/connection", status_code=status.HTTP_204_NO_CONTENT)
def disconnect(session: SessionDep) -> None:
    """Stop backing up. The backups already in Drive stay there."""
    state.clear_connection(session)
    session.commit()


@router.post("/run", status_code=status.HTTP_202_ACCEPTED)
def run_now(session: SessionDep, settings: SettingsDep) -> dict[str, bool]:
    if state.load_connection(session) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect Google Drive first.")
    try:
        (settings.backup_dir / REQUEST).touch()
    except OSError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The backup service is not running."
        ) from None
    return {"requested": True}


@public.get("/callback")
def callback(
    request: Request,
    session: SessionDep,
    oauth: OAuthDep,
    cipher: CipherDep,
    sessions: RestoreSessionsDep,
    state_param: Annotated[str, Query(alias="state")] = "",
    code: str = "",
    error: str = "",
) -> RedirectResponse:
    """Google returns here for both flows; what the sign-in was for decides who may complete it."""
    purpose = oauth.purpose_of(state_param)
    if error or not code or purpose is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google sign-in was cancelled, failed or expired.")
    if purpose == "backup":
        if not auth.is_signed_in(session, request.cookies.get(SESSION_COOKIE)):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in required")
    elif auth.is_setup(session):
        raise HTTPException(status.HTTP_409_CONFLICT, "Restore is only possible on a fresh install.")
    try:
        creds = oauth.exchange_code(state_param, code)
        email = account_email(creds)
    except OAuthStateError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    if purpose == "backup":
        if creds.refresh_token is None:  # exchange_code already refuses this for an offline flow
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google did not return a refresh token.")
        state.save_connection(session, cipher, email, creds.refresh_token)
        state.save_status(session, state.Status())
        session.commit()
        log.info("Drive backup connected")
        return RedirectResponse(f"/data?{urlencode({'drive': email})}", status.HTTP_303_SEE_OTHER)
    return RedirectResponse(f"/?{urlencode({'restore': sessions.add(creds)})}", status.HTTP_303_SEE_OTHER)


def _fresh_install(session: Session) -> None:
    if auth.is_setup(session):
        raise HTTPException(status.HTTP_409_CONFLICT, "Restore is only possible on a fresh install.")


@public.get("/restore/status")
def restore_status(session: SessionDep, settings: SettingsDep) -> RestoreStatusOut:
    return RestoreStatusOut(
        available=not auth.is_setup(session), google_configured=bool(settings.google_client_id)
    )


@public.get("/restore/connect")
def restore_connect(session: SessionDep, oauth: OAuthDep, settings: SettingsDep) -> RedirectResponse:
    _fresh_install(session)
    if not settings.google_client_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Google client id and secret are not set in .env.")
    return RedirectResponse(
        oauth.authorization_url(
            purpose="restore", scopes=SCOPES, redirect_uri=settings.drive_redirect_uri, offline=False
        )
    )


@public.get("/restore/backups")
def restore_backups(session: SessionDep, sessions: RestoreSessionsDep, key: str) -> list[RestoreBackupOut]:
    _fresh_install(session)
    creds = sessions.get(key)
    if creds is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The Google sign-in expired. Start again.")
    try:
        found = GoogleDriveStore(creds).list_backups()
    except RefreshError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google refused access. Start again.") from None
    return [
        RestoreBackupOut(id=b.id, name=b.name, created=b.created, size=b.size)
        for b in sorted(found, key=lambda b: b.created, reverse=True)
    ]


@public.post("/restore/prepare")
def restore_prepare(
    body: RestorePrepareIn,
    session: SessionDep,
    sessions: RestoreSessionsDep,
    settings: SettingsDep,
    cipher: CipherDep,
) -> RestorePrepareOut:
    """Download and check the chosen backup. Applying it is a host command (see the response)."""
    _fresh_install(session)
    creds = sessions.get(body.session)
    if creds is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The Google sign-in expired. Start again.")
    store = GoogleDriveStore(creds)
    chosen = next((b for b in store.list_backups() if b.id == body.backup_id), None)
    if chosen is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown backup")
    try:
        prepare(store, cipher, chosen, settings.backup_dir, code_head())
    except RestoreError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    return RestorePrepareOut(command="tools/restore-from-drive.sh")
