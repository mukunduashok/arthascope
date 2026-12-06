"""Email source rules: validating user-edited senders and building Gmail search queries."""

import re
from datetime import datetime

from app.db.models import EmailSource

# A full address (alerts@hdfcbank.bank.in) or a whole domain (*@axisbank.com).
_SENDER_RE = re.compile(r"^(?:\*|[a-z0-9._%+-]+)@[a-z0-9-]+(?:\.[a-z0-9-]+)+$")
# Date operators in user text would fight with the sync window we add.
_DATE_OPERATOR_RE = re.compile(r"\b(?:after|before|older_than|newer_than|older|newer):", re.I)
MAX_EXTRA_QUERY_LEN = 500


def validate_senders(senders: list[str]) -> list[str]:
    cleaned = sorted({s.strip().lower() for s in senders if s.strip()})
    bad = [s for s in cleaned if not _SENDER_RE.fullmatch(s)]
    if bad:
        raise ValueError(f"Invalid sender(s): {', '.join(bad)}. Use name@domain or *@domain.")
    return cleaned


def validate_extra_query(extra_query: str) -> str:
    extra_query = extra_query.strip()
    if len(extra_query) > MAX_EXTRA_QUERY_LEN:
        raise ValueError(f"Extra query must be at most {MAX_EXTRA_QUERY_LEN} characters.")
    if _DATE_OPERATOR_RE.search(extra_query):
        raise ValueError("Extra query must not contain date filters; the sync adds its own.")
    return extra_query


def build_query(source: EmailSource, after: datetime) -> str:
    if not source.senders:
        raise ValueError(f"Source {source.name!r} has no senders")
    parts = ["(" + " OR ".join(f"from:{s}" for s in source.senders) + ")"]
    if source.extra_query:
        parts.append(f"({source.extra_query})")
    # Epoch seconds are timezone-exact; Gmail's YYYY/MM/DD form is interpreted in Pacific time.
    parts.append(f"after:{int(after.timestamp())}")
    return " ".join(parts)
