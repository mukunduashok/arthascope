import logging
from collections.abc import Callable
from datetime import datetime
from functools import partial
from typing import Annotated
from urllib.parse import quote, urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import CipherDep, SessionDep, SettingsDep, get_or_404
from app.core.config import Settings
from app.db import locks
from app.db.models import (
    EmailSource,
    EmailStatus,
    GmailAccount,
    GmailAccountStatus,
    GmailSyncState,
    PdfPassword,
    Person,
    ProcessedEmail,
)
from app.db.session import get_session_factory
from app.domain import accounts
from app.gmail import jobs
from app.gmail.client import GmailApiClient
from app.gmail.oauth import OAuthService, OAuthStateError, save_account
from app.gmail.sources import validate_extra_query, validate_senders
from app.ingest.file_import import UPLOAD_PARSERS
from app.ingest.passwords import save_password
from app.ingest.runner import failure_reason

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/gmail", tags=["gmail"])


def _oauth(request: Request) -> OAuthService:
    service: OAuthService = request.app.state.oauth
    return service


OAuthDep = Annotated[OAuthService, Depends(_oauth)]


class SourceOut(BaseModel):
    name: str
    senders: list[str]
    extra_query: str
    parser: str
    enabled: bool
    has_password: bool
    accepts_uploads: bool  # statements of this source can be uploaded as files
    counts: dict[EmailStatus, int]  # across all accounts, by status


class SourceUpdate(BaseModel):
    senders: list[str] | None = None
    extra_query: str | None = None
    enabled: bool | None = None

    @field_validator("senders")
    @classmethod
    def _senders(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else validate_senders(v)

    @field_validator("extra_query")
    @classmethod
    def _extra_query(cls, v: str | None) -> str | None:
        return None if v is None else validate_extra_query(v)


class PasswordIn(BaseModel):
    label: str = Field(min_length=1, max_length=64, description="Whose password, e.g. 'Me' or 'Spouse'")
    password: str = Field(min_length=1, max_length=200)


class PasswordOut(BaseModel):
    id: int
    source: str
    label: str


class SourceSyncOut(BaseModel):
    source: str
    last_synced_at: datetime | None
    last_error: str | None


class AccountOut(BaseModel):
    id: int
    email: str
    status: GmailAccountStatus
    connected_at: datetime
    owner_id: int | None
    sync: list[SourceSyncOut]


class MailboxOwnerIn(BaseModel):
    owner_id: int | None


class EmailOut(BaseModel):
    """An email we couldn't read. Its content is never stored: open it in Gmail with `gmail_url`."""

    account_id: int
    account_email: str
    gmail_id: str
    source: str
    received_at: datetime
    error_code: str | None
    reason: str
    gmail_url: str


class EmailRetryIn(BaseModel):
    source: str | None = Field(default=None, description="Only this source; all by default")


class StatusOut(BaseModel):
    accounts: list[AccountOut]
    sources: list[SourceOut]
    syncing: bool  # a sync or re-read is running now (here or in the worker)


# --- Connect -----------------------------------------------------------------------------------


@router.get("/connect")
def connect(oauth: OAuthDep) -> RedirectResponse:
    return RedirectResponse(oauth.authorization_url())


@router.get("/callback")
def callback(
    session: SessionDep,
    oauth: OAuthDep,
    cipher: CipherDep,
    state: str = "",
    code: str = "",
    error: str = "",
) -> RedirectResponse:
    if error or not code:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google sign-in was cancelled or failed.")
    try:
        creds = oauth.exchange_code(state, code)
    except OAuthStateError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    email = GmailApiClient(creds).account_email()
    if not creds.refresh_token:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Google did not return a refresh token.")
    account = save_account(session, cipher, email, creds.refresh_token)
    session.commit()
    log.info("Gmail account %s connected", account.id)
    return RedirectResponse(f"/data?{urlencode({'connected': email})}", status.HTTP_303_SEE_OTHER)


# --- Status & sources --------------------------------------------------------------------------


@router.delete("/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def disconnect(account_id: int, session: SessionDep) -> None:
    """Forget an account and its sync history. Data already parsed from its emails is kept."""
    account = get_or_404(session, GmailAccount, account_id, "account")
    session.delete(account)
    session.commit()


@router.put("/accounts/{account_id}/owner")
def set_mailbox_owner(account_id: int, body: MailboxOwnerIn, session: SessionDep) -> dict[str, int]:
    """Whose mailbox this is. Accounts without an owner whose alerts arrive only here get this owner."""
    account = get_or_404(session, GmailAccount, account_id, "account")
    if body.owner_id is not None and session.get(Person, body.owner_id) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown person")
    account.owner_id = body.owner_id
    changed = accounts.assign_owners_from_mailboxes(session)
    session.commit()
    return {"accounts_assigned": changed}


@router.get("/emails")
def list_emails(
    session: SessionDep,
    email_status: Annotated[EmailStatus, Query(alias="status")] = EmailStatus.FAILED,
    source: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[EmailOut]:
    """Emails by status (default: the ones that failed to parse), newest first."""
    query = (
        select(ProcessedEmail, GmailAccount.email)
        .join(GmailAccount, ProcessedEmail.account_id == GmailAccount.id)
        .where(ProcessedEmail.status == email_status)
        .order_by(ProcessedEmail.received_at.desc())
        .limit(limit)
    )
    if source:
        query = query.where(ProcessedEmail.source == source)
    return [
        EmailOut(
            account_id=e.account_id,
            account_email=mailbox,
            gmail_id=e.gmail_id,
            source=e.source,
            received_at=e.received_at,
            error_code=e.error_code,
            reason=failure_reason(e.error_code),
            gmail_url=f"https://mail.google.com/mail/u/{quote(mailbox)}/#all/{e.gmail_id}",
        )
        for e, mailbox in session.execute(query)
    ]


@router.post("/emails/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_failed(
    session: SessionDep, settings: SettingsDep, background: BackgroundTasks, body: EmailRetryIn | None = None
) -> dict[str, str]:
    """Fetch and parse failed emails again (useful after a parser update or a temporary error)."""
    query = select(ProcessedEmail.source).where(ProcessedEmail.status == EmailStatus.FAILED).distinct()
    if body and body.source:
        query = query.where(ProcessedEmail.source == body.source)
    sources = list(session.scalars(query))
    for source in sources:
        background.add_task(_run_in_background, partial(_reprocess_failed, settings, source))
    return {"status": f"retrying failed emails of {len(sources)} source(s)"}


@router.post("/emails/{account_id}/{gmail_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
def dismiss_email(account_id: int, gmail_id: str, session: SessionDep) -> None:
    """Not a transaction (or not worth reading): mark it ignored. A newer parser still looks at it again."""
    row = get_or_404(session, ProcessedEmail, (account_id, gmail_id), "email")
    row.status = EmailStatus.IGNORED
    session.commit()


@router.get("/status")
def get_status(session: SessionDep) -> StatusOut:
    states: dict[int, list[SourceSyncOut]] = {}
    for st in session.scalars(select(GmailSyncState).order_by(GmailSyncState.source)):
        states.setdefault(st.account_id, []).append(
            SourceSyncOut(source=st.source, last_synced_at=st.last_synced_at, last_error=st.last_error)
        )
    mailboxes = [
        AccountOut(
            id=a.id,
            email=a.email,
            status=a.status,
            connected_at=a.connected_at,
            owner_id=a.owner_id,
            sync=states.get(a.id, []),
        )
        for a in session.scalars(select(GmailAccount).order_by(GmailAccount.id))
    ]
    return StatusOut(
        accounts=mailboxes, sources=_sources_out(session), syncing=locks.is_held(session, locks.GMAIL_JOBS)
    )


@router.get("/sources")
def list_sources(session: SessionDep) -> list[SourceOut]:
    return _sources_out(session)


@router.put("/sources/{name}")
def update_source(name: str, body: SourceUpdate, session: SessionDep) -> SourceOut:
    source = get_or_404(session, EmailSource, name, "source")
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(source, field, value)
    if source.enabled and not source.senders:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Add at least one sender before enabling.")
    session.commit()
    return _sources_out(session, name)[0]


@router.get("/passwords")
def list_passwords(session: SessionDep) -> list[PasswordOut]:
    """Labels only; passwords are never returned."""
    rows = session.scalars(select(PdfPassword).order_by(PdfPassword.source, PdfPassword.label))
    return [PasswordOut(id=r.id, source=r.source, label=r.label) for r in rows]


@router.put("/passwords/{source}", status_code=status.HTTP_202_ACCEPTED)
def set_password(
    source: str,
    body: PasswordIn,
    session: SessionDep,
    cipher: CipherDep,
    settings: SettingsDep,
    background: BackgroundTasks,
) -> dict[str, str]:
    """Add a password for a source, or replace the one with the same label. Emails that were waiting
    for a password are re-parsed in the background."""
    get_or_404(session, EmailSource, source, "source")
    save_password(session, cipher, source, body.label, body.password)
    session.commit()
    background.add_task(
        _run_in_background,
        lambda: jobs.run_reprocess(get_session_factory(), settings, source, [EmailStatus.NEEDS_PASSWORD]),
    )
    return {"status": "saved; re-parsing emails that needed a password"}


@router.delete("/passwords/{password_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_password(password_id: int, session: SessionDep) -> None:
    row = get_or_404(session, PdfPassword, password_id, "password")
    session.delete(row)
    session.commit()


# --- Sync --------------------------------------------------------------------------------------


@router.post("/sync", status_code=status.HTTP_202_ACCEPTED)
def trigger_sync(
    settings: SettingsDep,
    background: BackgroundTasks,
    backfill_days: Annotated[int | None, Query(ge=1, le=3650)] = None,
) -> dict[str, str]:
    background.add_task(
        _run_in_background, lambda: jobs.run_sync(get_session_factory(), settings, backfill_days)
    )
    return {"status": "sync started"}


def _reprocess_failed(settings: Settings, source: str) -> None:
    jobs.run_reprocess(get_session_factory(), settings, source, [EmailStatus.FAILED])


def _run_in_background(job: Callable[[], object]) -> None:
    try:
        job()
    except jobs.JobSkipped as exc:
        log.info("Gmail job skipped: %s", exc)
    except Exception:
        log.exception("Gmail job failed")


def _sources_out(session: Session, name: str | None = None) -> list[SourceOut]:
    counts: dict[str, dict[EmailStatus, int]] = {}
    count_query = select(ProcessedEmail.source, ProcessedEmail.status, func.count()).group_by(
        ProcessedEmail.source, ProcessedEmail.status
    )
    source_query = select(EmailSource).order_by(EmailSource.name)
    if name is not None:
        count_query = count_query.where(ProcessedEmail.source == name)
        source_query = source_query.where(EmailSource.name == name)
    for source_name, email_status, n in session.execute(count_query):
        counts.setdefault(source_name, {})[EmailStatus(email_status)] = n
    with_password = set(session.scalars(select(PdfPassword.source)))
    return [
        SourceOut(
            name=s.name,
            senders=s.senders,
            extra_query=s.extra_query,
            parser=s.parser,
            enabled=s.enabled,
            has_password=s.name in with_password,
            accepts_uploads=s.parser in UPLOAD_PARSERS,
            counts=counts.get(s.name, {}),
        )
        for s in session.scalars(source_query)
    ]
