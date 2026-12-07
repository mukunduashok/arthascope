import base64
import io
import logging
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.crypto import Cipher, InvalidToken, generate_key
from app.db.models import EmailSource
from app.gmail.sources import build_query, validate_extra_query, validate_senders
from app.ingest.message import FetchedEmail
from app.ingest.sender_auth import check_sender


def test_validate_senders_accepts_address_and_domain_and_normalises() -> None:
    assert validate_senders([" Alerts@HDFCBank.bank.in ", "*@axisbank.com", "*@axisbank.com", ""]) == [
        "*@axisbank.com",
        "alerts@hdfcbank.bank.in",
    ]


@pytest.mark.parametrize("bad", ["hdfcbank.net", "a@b", "x@y.com OR in:sent", "*@*.com"])
def test_validate_senders_rejects_bad_values(bad: str) -> None:
    with pytest.raises(ValueError, match="Invalid sender"):
        validate_senders([bad])


@pytest.mark.parametrize("bad", ["debited after:2020/01/01", "x newer_than:2d", "a" * 501])
def test_validate_extra_query_rejects_date_filters_and_long_text(bad: str) -> None:
    with pytest.raises(ValueError):
        validate_extra_query(bad)


def test_build_query() -> None:
    source = EmailSource(
        name="s", senders=["a@x.com", "*@y.in"], extra_query="has:attachment", parser="p", enabled=True
    )
    after = datetime(2026, 1, 1, tzinfo=UTC)
    assert (
        build_query(source, after)
        == f"(from:a@x.com OR from:*@y.in) (has:attachment) after:{int(after.timestamp())}"
    )


def test_build_query_without_senders_fails() -> None:
    with pytest.raises(ValueError):
        build_query(
            EmailSource(name="s", senders=[], extra_query="", parser="p", enabled=True), datetime.now(UTC)
        )


def test_cipher_round_trip_and_wrong_key() -> None:
    token = Cipher(generate_key()).encrypt("secret")
    assert b"secret" not in token
    with pytest.raises(InvalidToken):
        Cipher(generate_key()).decrypt(token)


def test_fetched_email_from_gmail_raw_message() -> None:
    mime = EmailMessage()
    mime["From"] = "Team Wint <receipts@wintwealth.com>"
    mime["Subject"] = "Your order receipt"
    mime.set_content("plain body")
    mime.add_alternative("<p>html body</p>", subtype="html")
    mime.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="cas.pdf")
    msg = {
        "id": "m1",
        "internalDate": "1764331200000",
        "raw": base64.urlsafe_b64encode(mime.as_bytes()).decode(),
    }

    email = FetchedEmail.from_gmail(msg)

    assert (email.gmail_id, email.sender, email.subject) == (
        "m1",
        "Team Wint <receipts@wintwealth.com>",
        "Your order receipt",
    )
    assert email.received_at == datetime.fromtimestamp(1764331200, tz=UTC)
    assert email.text.strip() == "plain body"
    assert "html body" in email.html
    assert [(a.filename, a.mime_type, a.content) for a in email.attachments] == [
        ("cas.pdf", "application/pdf", b"%PDF-1.4")
    ]


@pytest.mark.parametrize(
    ("auth_results", "expected"),
    [
        ("mx.google.com; dkim=pass header.i=@x.test; dmarc=pass (p=NONE) header.from=bank.test", None),
        ("mx.google.com; dkim=pass header.i=@comm.bank.test; spf=fail smtp.mailfrom=a@evil.test", None),
        ("mx.google.com; spf=pass (ip ok) smtp.mailfrom=bounce@comm.bank.test", None),
        (
            "mx.google.com; dkim=pass header.i=@esp.test; spf=pass smtp.mailfrom=a@esp.test",
            "SenderNotAuthenticated",
        ),
        (
            "mx.google.com; dkim=fail header.i=@bank.test; dmarc=fail header.from=bank.test",
            "SenderNotAuthenticated",
        ),
        ("mx.google.com; dmarc=pass header.from=evil.test", "SenderNotAuthenticated"),
        ("", "SenderNotAuthenticated"),
        # Parsed as RFC 8601 tokens: a quoted value or a nested comment cannot start a new entry.
        (
            'mx.google.com; dkim=fail header.i="@x.test; dkim=pass header.i=@bank.test"',
            "SenderNotAuthenticated",
        ),
        (
            "mx.google.com; dkim=fail (a (b); dkim=pass header.i=@bank.test) header.i=@x.test",
            "SenderNotAuthenticated",
        ),
        ("mx.google.com; dkim=fail (open; dkim=pass header.i=@bank.test", "SenderNotAuthenticated"),
        ('mx.google.com; dkim=pass header.i="@bank.test"', None),
    ],
)
def test_sender_needs_a_passing_result_that_matches_the_from_domain(
    auth_results: str, expected: str | None
) -> None:
    email = FetchedEmail(
        "m", datetime(2026, 11, 1, tzinfo=UTC), "x", "s", "", "", [], "alerts@bank.test", auth_results
    )
    assert check_sender(email, ["*@bank.test"]) == expected
    assert check_sender(email, ["other@bank.test"]) == "UnexpectedSender"


def test_only_gmails_topmost_authentication_results_is_trusted() -> None:
    def parse(*headers: tuple[str, str], sender: str = "A <a@bank.test>") -> FetchedEmail:
        mime = EmailMessage()
        for name, value in headers:
            mime[name] = value
        mime["From"] = sender
        mime.set_content("x")
        msg = {
            "id": "m",
            "internalDate": "1764331200000",
            "raw": base64.urlsafe_b64encode(mime.as_bytes()).decode(),
        }
        return FetchedEmail.from_gmail(msg)

    gmail = ("Authentication-Results", "mx.google.com; dmarc=pass header.from=bank.test")
    other_server = ("Authentication-Results", "mail.evil.test; dmarc=pass header.from=bank.test")

    assert parse(gmail).auth_results == gmail[1]
    assert parse(gmail).sender_address == "a@bank.test"
    assert parse(other_server, gmail).auth_results == ""  # the topmost one is not Gmail's
    assert parse(gmail, other_server).auth_results == gmail[1]
    assert parse(gmail, sender="a@bank.test, b@evil.test").sender_address == ""


def test_database_errors_are_logged_without_the_values_in_them(engine: Engine) -> None:
    from app.core.logs import DATABASE_ERROR, HideDatabaseErrorDetails
    from app.db.session import get_engine

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(HideDatabaseErrorDetails())
    logger = logging.getLogger("test.hide_database_errors")
    logger.addHandler(handler)
    value = "-".join(["salary", "82500"])  # not a literal: tracebacks print source lines
    try:
        with pytest.raises(DBAPIError) as caught, get_engine().connect() as conn:
            conn.execute(text("SELECT CAST(:v AS integer)"), {"v": value})
        logger.error("Job failed", exc_info=caught.value)
    finally:
        logger.removeHandler(handler)

    assert "[SQL parameters hidden" in str(caught.value)  # the engine hides the parameters ...
    assert value in str(caught.value)  # ... but the database's own message still quotes the value
    logged = stream.getvalue()
    assert value not in logged  # so the filter removes it from what is logged
    assert "Traceback" in logged
    assert DATABASE_ERROR in logged


def test_access_log_lines_lose_the_query_string() -> None:
    from app.core.logs import HideQueryString

    args = ("127.0.0.1:1", "GET", "/api/gmail/callback?code=4/abc&state=x", "1.1", 302)
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s "%s %s HTTP/%s" %d', args, None)
    HideQueryString().filter(record)
    assert record.getMessage() == '127.0.0.1:1 "GET /api/gmail/callback HTTP/1.1" 302'


def test_worker_heartbeat_is_alive_only_when_fresh(tmp_path: Path) -> None:
    from app.core import heartbeat

    beat_file = tmp_path / "beat"
    assert heartbeat.is_alive(path=beat_file) is False  # the worker has not beaten yet
    beat_file.touch()
    now = beat_file.stat().st_mtime
    assert heartbeat.is_alive(now=now + heartbeat.MAX_AGE_SECONDS, path=beat_file) is True
    assert heartbeat.is_alive(now=now + heartbeat.MAX_AGE_SECONDS + 1, path=beat_file) is False
