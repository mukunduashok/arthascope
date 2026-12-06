from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from google.auth.exceptions import RefreshError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.crypto import Cipher
from app.db.models import EmailSource, EmailStatus, GmailAccount, GmailSyncState, PdfPassword, ProcessedEmail
from app.gmail import sync
from app.ingest.message import Attachment, FetchedEmail
from app.parsers import ParseContext, Parser, PasswordRequiredError
from tests.conftest import FakeGmail, make_email

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


def add_account(session: Session, email: str = "me@gmail.com") -> int:
    account = GmailAccount(email=email, refresh_token_enc=b"x")
    session.add(account)
    session.commit()
    return account.id


@pytest.fixture(autouse=True)
def account_id(session: Session) -> int:
    return add_account(session)


def add_source(session: Session, name: str = "bank", parser: str = "p", enabled: bool = True) -> EmailSource:
    source = EmailSource(
        name=name, senders=["*@bank.example"], extra_query="", parser=parser, enabled=enabled
    )
    session.add(source)
    session.commit()
    return source


def statuses(session: Session) -> dict[str, str]:
    return {gid: st for gid, st in session.execute(select(ProcessedEmail.gmail_id, ProcessedEmail.status))}


def run(
    session: Session,
    gmail: FakeGmail,
    cipher: Cipher,
    parsers: dict[str, Parser],
    account: int = 0,
    **kw: int,
) -> dict[str, sync.Stats]:
    account = account or session.scalars(select(GmailAccount.id).order_by(GmailAccount.id)).first() or 0
    return sync.sync_account(
        session, gmail, cipher, account, lookback_days=60, parsers=parsers, now=NOW, **kw
    )


def test_new_emails_without_parser_are_pending_and_not_refetched(session: Session, cipher: Cipher) -> None:
    add_source(session)
    gmail = FakeGmail([make_email("a"), make_email("b")])

    assert run(session, gmail, cipher, {}) == {"bank": {"pending": 2}}
    assert statuses(session) == {"a": "pending", "b": "pending"}

    gmail.fetched.clear()
    assert run(session, gmail, cipher, {}) == {"bank": {}}
    assert gmail.fetched == []


def test_parser_outcomes_are_recorded_and_one_failure_does_not_stop_others(
    session: Session, cipher: Cipher, account_id: int
) -> None:
    add_source(session)

    def parse(email: FetchedEmail, _ctx: ParseContext) -> bool:
        if email.gmail_id == "bad":
            raise ValueError("boom with personal data")
        return email.gmail_id == "good"

    gmail = FakeGmail([make_email("good"), make_email("bad"), make_email("promo")])
    result = run(session, gmail, cipher, {"p": Parser("1", parse)})

    assert result == {"bank": {"parsed": 1, "failed": 1, "ignored": 1}}
    bad = session.get_one(ProcessedEmail, (account_id, "bad"))
    assert (bad.status, bad.error_code, bad.parser_version) == ("failed", "ValueError", "1")


def test_unverified_senders_are_recorded_and_never_parsed(
    session: Session, cipher: Cipher, account_id: int
) -> None:
    add_source(session)
    forged = replace(make_email("forged"), auth_results="mx.google.com; dmarc=fail header.from=bank.example")
    other = replace(make_email("other"), sender_address="alerts@evil.example")
    parsed: list[str] = []

    def parse(email: FetchedEmail, _ctx: ParseContext) -> bool:
        parsed.append(email.gmail_id)
        return True

    result = run(session, FakeGmail([make_email("real"), forged, other]), cipher, {"p": Parser("1", parse)})

    assert result == {"bank": {"parsed": 1, "unverified": 2}}
    assert parsed == ["real"]
    assert session.get_one(ProcessedEmail, (account_id, "forged")).error_code == "SenderNotAuthenticated"
    assert session.get_one(ProcessedEmail, (account_id, "other")).error_code == "UnexpectedSender"


def test_an_oversized_attachment_is_recorded_as_failed_without_parsing(
    session: Session, cipher: Cipher, account_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_source(session)
    monkeypatch.setattr("app.ingest.runner.MAX_ATTACHMENT_BYTES", 10)
    big = replace(make_email("big"), attachments=[Attachment("s.pdf", "application/pdf", b"x" * 11)])

    def parse(_email: FetchedEmail, _ctx: ParseContext) -> bool:
        raise AssertionError("must not be parsed")

    assert run(session, FakeGmail([big]), cipher, {"p": Parser("1", parse)}) == {"bank": {"failed": 1}}
    assert session.get_one(ProcessedEmail, (account_id, "big")).error_code == "AttachmentTooLarge"


def test_failed_parser_writes_are_rolled_back(session: Session, cipher: Cipher) -> None:
    add_source(session)
    add_source(session, name="scratch", enabled=False)

    def parse(email: FetchedEmail, ctx: ParseContext) -> bool:
        ctx.session.add(
            EmailSource(name=f"w-{email.gmail_id}", senders=[], extra_query="", parser="x", enabled=False)
        )
        ctx.session.flush()
        raise RuntimeError

    run(session, FakeGmail([make_email("a")]), cipher, {"p": Parser("1", parse)})

    assert session.get(EmailSource, "w-a") is None
    assert statuses(session) == {"a": "failed"}


def test_sync_window_uses_lookback_then_last_sync_then_backfill(session: Session, cipher: Cipher) -> None:
    add_source(session)
    gmail = FakeGmail([])

    run(session, gmail, cipher, {})
    run(session, gmail, cipher, {})
    run(session, gmail, cipher, {}, backfill_days=730)

    afters = [int(q.rsplit("after:", 1)[1]) for q in gmail.queries]
    assert afters == [
        int((NOW - timedelta(days=60)).timestamp()),
        int((NOW - sync.SYNC_OVERLAP).timestamp()),
        int((NOW - timedelta(days=730)).timestamp()),
    ]


def test_disabled_sources_are_skipped_and_errors_are_isolated(
    session: Session, cipher: Cipher, account_id: int
) -> None:
    add_source(session, name="off", enabled=False)
    broken = add_source(session, name="broken")
    broken.senders = []  # build_query will fail
    add_source(session, name="ok")
    session.commit()

    result = run(session, FakeGmail([make_email("a")]), cipher, {})

    assert result == {"broken": {"error": 1}, "ok": {"pending": 1}}
    assert session.get_one(GmailSyncState, (account_id, "broken")).last_error == "ValueError"
    assert session.get_one(GmailSyncState, (account_id, "ok")).last_synced_at == NOW


def test_pending_and_outdated_failures_are_retried_when_parser_changes(
    session: Session, cipher: Cipher
) -> None:
    add_source(session)
    gmail = FakeGmail([make_email("a"), make_email("b")])
    run(session, gmail, cipher, {})  # no parser yet -> pending

    def flaky(email: FetchedEmail, _ctx: ParseContext) -> bool:
        if email.gmail_id == "b":
            raise ValueError
        return True

    result = run(session, gmail, cipher, {"p": Parser("1", flaky)})
    assert result["bank"] == {"retried_parsed": 1, "retried_failed": 1}

    # Same version: the failure is not retried again.
    gmail.fetched.clear()
    run(session, gmail, cipher, {"p": Parser("1", flaky)})
    assert gmail.fetched == []

    # Fixed parser, new version: retried and parsed.
    result = run(session, gmail, cipher, {"p": Parser("2", lambda *_: True)})
    assert result["bank"] == {"retried_parsed": 1}
    assert statuses(session) == {"a": "parsed", "b": "parsed"}

    # Ignored emails are retried when the version changes too; parsed ones never are.
    session.execute(update(ProcessedEmail).where(ProcessedEmail.gmail_id == "b").values(status="ignored"))
    session.commit()
    gmail.fetched.clear()
    run(session, gmail, cipher, {"p": Parser("3", lambda *_: True)})
    assert gmail.fetched == ["b"]


def test_wrong_password_then_reprocess_with_new_password(
    session: Session, cipher: Cipher, account_id: int
) -> None:
    add_source(session)
    seen: list[list[str]] = []
    refs: list[str] = []

    def parse(_e: FetchedEmail, ctx: ParseContext) -> bool:
        seen.append(ctx.passwords)
        refs.append(ctx.source_ref)
        if "NEWPAN1234" not in ctx.passwords:
            raise PasswordRequiredError
        return True

    parsers = {"p": Parser("1", parse)}
    gmail = FakeGmail([make_email("cas")])
    run(session, gmail, cipher, parsers)
    assert statuses(session) == {"cas": "needs_password"}

    session.add(PdfPassword(source="bank", label="Me", password_enc=cipher.encrypt("OLDPAN0000")))
    session.add(PdfPassword(source="bank", label="Spouse", password_enc=cipher.encrypt("NEWPAN1234")))
    session.commit()
    stats = sync.reprocess(session, gmail, cipher, account_id, "bank", [EmailStatus.NEEDS_PASSWORD], parsers)

    assert stats == {"parsed": 1}
    assert seen == [[], ["OLDPAN0000", "NEWPAN1234"]]
    assert refs == [f"{account_id}:cas"] * 2
    assert statuses(session) == {"cas": "parsed"}


def test_revoked_token_stops_the_sync(session: Session, cipher: Cipher) -> None:
    add_source(session)

    class RevokedGmail(FakeGmail):
        def list_message_ids(self, query: str) -> list[str]:
            raise RefreshError("invalid_grant")

    with pytest.raises(RefreshError):
        run(session, RevokedGmail([]), cipher, {})


def test_accounts_are_tracked_separately_even_with_the_same_gmail_id(
    session: Session, cipher: Cipher, account_id: int
) -> None:
    add_source(session)
    other = add_account(session, "spouse@gmail.com")
    gmail = FakeGmail([make_email("same-id")])

    run(session, gmail, cipher, {}, account=account_id)
    run(session, gmail, cipher, {}, account=other)

    rows = session.execute(select(ProcessedEmail.account_id, ProcessedEmail.gmail_id)).all()
    assert sorted(rows) == sorted([(account_id, "same-id"), (other, "same-id")])
    # Each account has its own sync progress, so the second account's first sync also uses the lookback.
    assert gmail.queries[0].endswith(f"after:{int((NOW - timedelta(days=60)).timestamp())}")
    assert gmail.queries[1].endswith(f"after:{int((NOW - timedelta(days=60)).timestamp())}")
