"""Entry points used by the API and the worker: run a Gmail job for every connected account."""

import logging
from collections.abc import Callable
from datetime import timedelta

from google.auth.exceptions import RefreshError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.crypto import Cipher
from app.core.time import today_ist
from app.db import locks
from app.db.locks import session_lock
from app.db.models import EmailStatus, GmailAccount, GmailAccountStatus
from app.domain import categorize, transfers
from app.gmail import sync
from app.gmail.client import GmailApiClient, GmailClient
from app.gmail.oauth import load_credentials

log = logging.getLogger(__name__)

_RECENT_DAYS = 90  # how far back a regular sync looks for new transfers

# (session, client, cipher, account_id) -> result
type AccountJob[T] = Callable[[Session, GmailClient, Cipher, int], T]


class JobSkipped(Exception):
    """Another Gmail job is running, or no active account is connected."""


def run_sync(
    session_factory: sessionmaker[Session], settings: Settings, backfill_days: int | None = None
) -> dict[str, dict[str, sync.Stats]]:
    results = _run(
        session_factory,
        settings,
        lambda s, c, k, a: sync.sync_account(
            s, c, k, a, lookback_days=settings.initial_lookback_days, backfill_days=backfill_days
        ),
    )
    with session_factory() as session:
        # New transactions get merchants and categories, then transfers / investment cash flows are taken
        # out of spending. Only recent rows can have changed: a sync adds emails from `after` onwards.
        window = max(backfill_days or 0, settings.initial_lookback_days, _RECENT_DAYS)
        categorize.refresh(session, full=False)
        transfers.detect(session, since=today_ist() - timedelta(days=window))
        session.commit()
    return results


def run_reprocess(
    session_factory: sessionmaker[Session], settings: Settings, source: str, statuses: list[EmailStatus]
) -> dict[str, sync.Stats]:
    return _run(session_factory, settings, lambda s, c, k, a: sync.reprocess(s, c, k, a, source, statuses))


def _run[T](session_factory: sessionmaker[Session], settings: Settings, job: AccountJob[T]) -> dict[str, T]:
    """Run `job` for each active account, one account at a time. Returns results by account email."""
    cipher = settings.cipher
    with session_factory() as session, session_lock(session, locks.GMAIL_JOBS) as got:
        # API and worker never sync at once.
        if not got:
            raise JobSkipped("Another Gmail sync is already running.")
        return _for_each_account(session, cipher, settings, job)


def _for_each_account[T](
    session: Session, cipher: Cipher, settings: Settings, job: AccountJob[T]
) -> dict[str, T]:
    accounts = session.scalars(
        select(GmailAccount).where(GmailAccount.status == GmailAccountStatus.ACTIVE).order_by(GmailAccount.id)
    ).all()
    if not accounts:
        raise JobSkipped("No connected Gmail account.")
    results: dict[str, T] = {}
    for account in accounts:
        client = GmailApiClient(load_credentials(account, cipher, settings))
        try:
            results[account.email] = job(session, client, cipher, account.id)
        except RefreshError:
            # Only this account needs attention; the others keep syncing.
            log.warning("Gmail token rejected for account %s; needs reconnect", account.id)
            account.status = GmailAccountStatus.NEEDS_RECONNECT
            session.commit()
    return results
