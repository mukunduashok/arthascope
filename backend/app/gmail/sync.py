"""Fetch → parse → record, for one Gmail account. Email content lives only in memory while parsed."""

import logging
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TypedDict

from google.auth.exceptions import RefreshError
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.crypto import Cipher
from app.db.models import EmailSource, EmailStatus, GmailSyncState, ProcessedEmail
from app.gmail.client import BATCH_SIZE, GmailClient
from app.gmail.sources import build_query
from app.ingest.message import FetchedEmail
from app.ingest.passwords import passwords_for
from app.ingest.runner import run_parser
from app.ingest.sender_auth import check_sender
from app.parsers import PARSERS, ParseContext, Parser

log = logging.getLogger(__name__)

# Small overlap so emails that arrive late in Gmail are not missed; duplicates are skipped by id.
SYNC_OVERLAP = timedelta(days=1)

type Stats = dict[str, int]


class _ProcessedRow(TypedDict):
    account_id: int
    gmail_id: str
    source: str
    received_at: datetime
    status: EmailStatus
    parser_version: str | None
    error_code: str | None
    processed_at: datetime


@dataclass(frozen=True, slots=True)
class _Ctx:
    session: Session
    client: GmailClient
    cipher: Cipher
    account_id: int
    parsers: Mapping[str, Parser]


def sync_account(
    session: Session,
    client: GmailClient,
    cipher: Cipher,
    account_id: int,
    *,
    lookback_days: int,
    backfill_days: int | None = None,
    parsers: Mapping[str, Parser] = PARSERS,
    now: datetime | None = None,
) -> dict[str, Stats]:
    """Sync every enabled source for one account. `backfill_days` re-scans that far back instead of
    from the last sync. Raises RefreshError if the account's token is no longer valid."""
    ctx = _Ctx(session, client, cipher, account_id, parsers)
    now = now or datetime.now(UTC)
    results: dict[str, Stats] = {}
    sources = session.scalars(select(EmailSource).where(EmailSource.enabled).order_by(EmailSource.name)).all()
    for source in sources:
        state = session.get(GmailSyncState, (account_id, source.name)) or GmailSyncState(
            account_id=account_id, source=source.name
        )
        if backfill_days is not None:
            after = now - timedelta(days=backfill_days)
        elif state.last_synced_at is not None:
            after = state.last_synced_at - SYNC_OVERLAP
        else:
            after = now - timedelta(days=lookback_days)
        try:
            stats = _sync_source(ctx, source, after)
            stats |= _retry_outdated(ctx, source)
            state.last_synced_at = now
            state.last_error = None
        except RefreshError:
            session.rollback()
            raise
        except Exception as exc:
            session.rollback()
            log.exception("Sync failed for account %s source %s", account_id, source.name)
            state.last_error = type(exc).__name__
            stats = {"error": 1}
        session.merge(state)
        session.commit()
        results[source.name] = stats
        log.info("Account %s source %s synced: %s", account_id, source.name, stats)
    return results


def reprocess(
    session: Session,
    client: GmailClient,
    cipher: Cipher,
    account_id: int,
    source_name: str,
    statuses: Iterable[EmailStatus],
    parsers: Mapping[str, Parser] = PARSERS,
) -> Stats:
    """Re-fetch and re-parse one account's emails of a source by status, e.g. after a new PDF password."""
    ctx = _Ctx(session, client, cipher, account_id, parsers)
    ids = list(
        session.scalars(
            select(ProcessedEmail.gmail_id).where(
                ProcessedEmail.account_id == account_id,
                ProcessedEmail.source == source_name,
                ProcessedEmail.status.in_(list(statuses)),
            )
        )
    )
    stats = _fetch_and_process(ctx, session.get_one(EmailSource, source_name), ids)
    session.commit()
    return stats


def _sync_source(ctx: _Ctx, source: EmailSource, after: datetime) -> Stats:
    ids = ctx.client.list_message_ids(build_query(source, after))
    known = set(
        ctx.session.scalars(
            select(ProcessedEmail.gmail_id).where(
                ProcessedEmail.account_id == ctx.account_id, ProcessedEmail.gmail_id.in_(ids)
            )
        )
    )
    return _fetch_and_process(ctx, source, [i for i in ids if i not in known])


def _retry_outdated(ctx: _Ctx, source: EmailSource) -> Stats:
    """Pick up `pending` emails once a parser exists, and `failed` / `ignored` ones once the parser
    version changes (a newer parser may understand them)."""
    parser = ctx.parsers.get(source.parser)
    if parser is None:
        return {}
    ids = list(
        ctx.session.scalars(
            select(ProcessedEmail.gmail_id).where(
                ProcessedEmail.account_id == ctx.account_id,
                ProcessedEmail.source == source.name,
                ProcessedEmail.status.in_([EmailStatus.PENDING, EmailStatus.FAILED, EmailStatus.IGNORED]),
                or_(
                    ProcessedEmail.parser_version.is_(None),
                    ProcessedEmail.parser_version != parser.version,
                ),
            )
        )
    )
    stats = _fetch_and_process(ctx, source, ids)
    return {f"retried_{k}": v for k, v in stats.items()}


def _fetch_and_process(ctx: _Ctx, source: EmailSource, ids: list[str]) -> Stats:
    if not ids:
        return {}
    parser = ctx.parsers.get(source.parser)
    passwords = passwords_for(ctx.session, ctx.cipher, source.name)
    counts: Counter[str] = Counter()
    for start in range(0, len(ids), BATCH_SIZE):
        emails = ctx.client.fetch(ids[start : start + BATCH_SIZE])
        rows = [_process_one(ctx, source, parser, email, passwords) for email in emails]
        _upsert_processed(ctx.session, rows)
        ctx.session.commit()  # keep progress per batch; a crash later just re-fetches the rest
        counts.update(row["status"].value for row in rows)
    return dict(counts)


def _process_one(
    ctx: _Ctx, source: EmailSource, parser: Parser | None, email: FetchedEmail, passwords: list[str]
) -> _ProcessedRow:
    row: _ProcessedRow = {
        "account_id": ctx.account_id,
        "gmail_id": email.gmail_id,
        "source": source.name,
        "received_at": email.received_at,
        "status": EmailStatus.PENDING,
        "parser_version": None,
        "error_code": None,
        "processed_at": datetime.now(UTC),
    }
    if parser is None:
        return row
    if reason := check_sender(email, source.senders):
        # Never parse mail that only looks like it came from the bank; the owner can upload it instead.
        log.warning("Email %s skipped for source %s: %s", email.gmail_id, source.name, reason)
        row["status"] = EmailStatus.UNVERIFIED
        row["error_code"] = reason
        return row
    row["parser_version"] = parser.version
    parse_ctx = ParseContext(
        session=ctx.session,
        passwords=passwords,
        source_ref=f"{ctx.account_id}:{email.gmail_id}",
        cipher=ctx.cipher,
        mailbox_id=ctx.account_id,
    )
    result = run_parser(ctx.session, parser, email, parse_ctx)
    row["status"] = result.status
    row["error_code"] = result.error_code
    return row


def _upsert_processed(session: Session, rows: list[_ProcessedRow]) -> None:
    if not rows:
        return
    stmt = insert(ProcessedEmail).values(rows)
    updatable = ("status", "parser_version", "error_code", "processed_at")
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[ProcessedEmail.account_id, ProcessedEmail.gmail_id],
            set_={c: stmt.excluded[c] for c in updatable},
        )
    )
