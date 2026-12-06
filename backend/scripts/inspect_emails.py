"""Dev helper: show the shape of stored-source emails without personal data.

Prints sender, subject (digits masked) and attachment names for a source, grouped.
Usage (inside the api container): python -m scripts.inspect_emails <source> [--body N] [--status S]
--body N prints the first N body lines of one email per subject group, with letters kept
but digits masked; review before sharing.
"""

import argparse
import re
from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.models import GmailAccount, ProcessedEmail
from app.db.session import get_session_factory
from app.gmail.client import GmailApiClient
from app.gmail.oauth import load_credentials

_AMOUNT = re.compile(r"(?:Rs\.?|INR)\s*\d")
_GREETING = re.compile(r"^(hi|hey|hello|dear|congratulations|congrats|welcome)\b.*", re.I)


# Alert vocabulary shown as-is in --sentences; every other word is replaced, so names never appear.
_KEEP = set(
    """rs inr is has been debited credited from to your account a/c ac by on via vpa upi transaction reference
    number no ref the and of for at in with card credit debit hdfc bank rupay sbi icici successfully available
    balance avl bal imps neft rtgs nach ach spent withdrawal deposit amount received date details info
    transferred sender beneficiary ending xx thank you not if did authorize this please report it immediately
    calling or sms block cc warm regards dear customer greetings alert check now made using payment towards
    is was at an atm cash machine net banking online merchant pos purchase txn transaction""".split()  # noqa: SIM905
)


def _strict(text: str) -> str:
    """Only alert vocabulary survives; other words -> 'w', UPI ids -> '<vpa>', digits -> 9."""
    out = []
    for token in re.sub(r"\d", "9", text).split():
        if "@" in token:
            out.append("<vpa>")
            continue
        word = re.sub(r"[^A-Za-z/]", "", token)
        out.append(token if not word or word.lower() in _KEEP else re.sub(r"[A-Za-z]+", "w", token))
    return " ".join(out)


def _mask(text: str) -> str:
    """Digits -> 9; greetings, sender/payee names and VPAs are replaced."""
    text = _GREETING.sub("<greeting>", re.sub(r"\d", "9", text))
    # Names of other people: senders, payees, VPAs.
    text = re.sub(
        r"\b(Sender|Name|Beneficiary|Payee|Remitter|Transferred to|Deposit by"
        r"|Statement of|Dear)\s*:?\s*[^(/.]+",
        r"\1 <X> ",
        text,
    )
    return re.sub(r"VPA:?\s*[^\s)]+", "VPA <X>", text)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("--body", type=int, default=0)
    ap.add_argument("--status", help="only emails with this processed status, e.g. failed")
    ap.add_argument(
        "--on", action="append", default=[], help="only emails received on this date (repeatable)"
    )
    ap.add_argument("--sentences", action="store_true", help="count distinct masked amount lines")
    args = ap.parse_args()
    settings = get_settings()
    cipher = settings.cipher
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    samples: dict[tuple[str, str], str] = {}
    sentences: Counter[str] = Counter()
    with get_session_factory()() as db:
        query = select(ProcessedEmail.account_id, ProcessedEmail.gmail_id).where(
            ProcessedEmail.source == args.source
        )
        if args.status:
            query = query.where(ProcessedEmail.status == args.status)
        if args.on:
            query = query.where(
                func.date(ProcessedEmail.received_at).in_([date.fromisoformat(d) for d in args.on])
            )
        rows = db.execute(query).all()
        by_account: dict[int, list[str]] = defaultdict(list)
        for account_id, gmail_id in rows:
            by_account[account_id].append(gmail_id)
        for account_id, ids in by_account.items():
            client = GmailApiClient(load_credentials(db.get_one(GmailAccount, account_id), cipher, settings))
            for email in client.fetch(ids):
                sender = re.search(r"[\w.+-]+@[\w.-]+", email.sender)
                key = (sender.group(0).lower() if sender else "?", _mask(email.subject))
                groups[key].append(email.received_at.date().isoformat())
                body = email.text or re.sub(r"<[^>]+>", "\n", email.html)
                samples.setdefault(key, body)
                if args.sentences:
                    body_lines = [" ".join(ln.split()) for ln in body.splitlines() if ln.strip()]
                    i = next((n for n, ln in enumerate(body_lines) if _AMOUNT.search(ln)), None)
                    # The amount line plus the next few lines: enough to see the layout.
                    hit = " / ".join(body_lines[i : i + 4]) if i is not None else ""
                    sentences[_strict(hit)[:400]] += 1
    for (from_, subject), dates in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        print(f"{len(dates):3} {from_:35} {subject[:80]}  [{min(dates)}..{max(dates)}]")
        if args.body:
            lines = [ln.strip() for ln in samples[(from_, subject)].splitlines() if ln.strip()]
            for prev, ln in zip(["", *lines], lines[: args.body], strict=False):
                # The value after a "... NAME" label is a person's name.
                print("      |", "<X>" if re.search(r"\bname\b", prev, re.I) else _mask(ln)[:400])

    for sentence, n in sentences.most_common():
        print(f"{n:3} {sentence}")


if __name__ == "__main__":
    main()
