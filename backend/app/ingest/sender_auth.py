"""Is an email really from the sender its source expects?

Gmail's `from:` search matches the unauthenticated From header, and the bank list is public, so anyone can
send mail that looks like a bank alert or a statement. Gmail records what it verified in the
`Authentication-Results` header it adds on arrival (see `FetchedEmail.auth_results`). We parse only mail from
a listed From address that passes DMARC, or has a passing DKIM or SPF result for the From domain.
"""

from collections.abc import Iterable

from app.ingest.message import FetchedEmail

NOT_AUTHENTICATED = "SenderNotAuthenticated"
UNEXPECTED_SENDER = "UnexpectedSender"


def check_sender(email: FetchedEmail, senders: Iterable[str]) -> str | None:
    """None if the email may be parsed, else the reason code it is skipped with."""
    address = email.sender_address.lower()
    if not _listed(address, senders):
        return UNEXPECTED_SENDER
    domain = address.rpartition("@")[2]
    for method, result, properties in _results(email.auth_results):
        if result != "pass":
            continue
        if method == "dmarc" and _domain(properties.get("header.from")) == domain:
            return None  # DMARC passes only when DKIM or SPF passed and matches the From domain
        if method == "dkim" and _aligned(
            _domain(properties.get("header.d") or properties.get("header.i")), domain
        ):
            return None
        if method == "spf" and _aligned(_domain(properties.get("smtp.mailfrom")), domain):
            return None
    return NOT_AUTHENTICATED


def _listed(address: str, senders: Iterable[str]) -> bool:
    """`senders` holds full addresses or `*@domain` (see gmail/sources.py)."""
    domain = address.rpartition("@")[2]
    return bool(address) and any(s == address or s == f"*@{domain}" for s in senders)


def _results(header: str) -> list[tuple[str, str, dict[str, str]]]:
    """(method, result, properties) per entry of `mx.google.com; dkim=pass header.i=@x.com; spf=pass ...`.
    Empty if the header is malformed, so a broken one never authenticates anything."""
    entries = _entries(header)[1:]  # the first item names the server that checked
    parsed: list[tuple[str, str, dict[str, str]]] = []
    for words in entries:
        if not words or "=" not in words[0]:
            continue
        method, _, result = words[0].partition("=")
        properties = dict(w.split("=", 1) for w in words[1:] if "=" in w)
        parsed.append((method.lower(), result.lower(), {k.lower(): v for k, v in properties.items()}))
    return parsed


def _entries(header: str) -> list[list[str]]:
    """Split a header into `;`-separated entries of whitespace-separated words (RFC 8601 / RFC 5322): comments
    `(...)` nest and may hold `\\`-escaped characters, quoted strings keep their `;`, spaces and parentheses
    and lose their quotes. Returns [] when a comment or string is not closed."""
    entries: list[list[str]] = [[]]
    word: list[str] = []
    in_word = False  # an empty quoted string `""` is still a word
    depth = 0  # comment nesting
    quoted = False
    escaped = False

    def end_word() -> None:
        nonlocal in_word
        if in_word:
            entries[-1].append("".join(word))
            word.clear()
            in_word = False

    for ch in header:
        if escaped:
            escaped = False
            if not depth:
                word.append(ch)
                in_word = True
        elif ch == "\\" and (depth or quoted):
            escaped = True
        elif depth:
            depth += (ch == "(") - (ch == ")")
        elif quoted:
            if ch == '"':
                quoted = False
            else:
                word.append(ch)
        elif ch == '"':
            quoted = in_word = True
        elif ch == "(":
            depth = 1
            end_word()  # a comment separates words
        elif ch == ";":
            end_word()
            entries.append([])
        elif ch.isspace():
            end_word()
        else:
            word.append(ch)
            in_word = True
    if depth or quoted or escaped:
        return []
    end_word()
    return entries


def _domain(value: str | None) -> str:
    """The domain of `@x.com`, `a@x.com` or `x.com`, without quotes."""
    return (value or "").strip('"').rpartition("@")[2].lower()


def _aligned(checked: str, from_domain: str) -> bool:
    """Relaxed alignment: the same domain, or one is a subdomain of the other (no public-suffix list needed:
    nobody can sign or send as a public suffix such as `bank.in`)."""
    if not checked:
        return False
    return (
        checked == from_domain or from_domain.endswith(f".{checked}") or checked.endswith(f".{from_domain}")
    )
