"""Text helpers shared by email parsers."""

import html
import re
from datetime import date, datetime
from decimal import Decimal
from html.parser import HTMLParser

_SKIP_TAGS = {"style", "script", "head", "title"}
_BLOCK_TAGS = {
    "br",
    "p",
    "div",
    "tr",
    "td",
    "th",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "table",
    "span",
    "a",
    "b",
    "strong",
}


class _LineCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def lines(text: str, html_body: str) -> list[str]:
    """Non-empty, whitespace-normalised lines of an email (HTML preferred: it keeps label/value structure)."""
    if html_body:
        collector = _LineCollector()
        collector.feed(html_body)
        raw = "".join(collector.parts)
    else:
        raw = text
    out = []
    for line in html.unescape(raw).replace("\xa0", " ").splitlines():
        line = " ".join(line.split())
        if line:
            out.append(line)
    return out


def label_key(label: str) -> str:
    """'Interest amount (Pre-TDS)' and 'INTEREST AMOUNT(PRE-TDS):' both become 'INTERESTAMOUNTPRETDS'."""
    return re.sub(r"[^A-Z]", "", label.upper())


def labelled_values(body: list[str], labels: set[str]) -> dict[str, str]:
    """Values of 'Label' lines, taken from the next line that is not a '(note)'. First occurrence wins."""
    out: dict[str, str] = {}
    for i, line in enumerate(body):
        key = label_key(line)
        if key not in labels or key in out:
            continue
        value = next((v for v in body[i + 1 : i + 4] if not v.startswith("(")), None)
        if value is not None:
            out[key] = value
    return out


def money(text: str | None) -> Decimal | None:
    """The first number in `text`; '₹' and thousands commas are ignored and '(1,234.00)' is negative."""
    if text is None:
        return None
    match = re.search(r"-?[\d,]*\d(?:\.\d+)?", text.replace("₹", ""))
    if match is None:
        return None
    value = Decimal(match.group(0).replace(",", ""))
    stripped = text.strip()
    return -value if stripped.startswith("(") and stripped.endswith(")") else value


def number(text: str) -> Decimal:
    """`money` for text a pattern has already matched as a number."""
    value = money(text)
    if value is None:
        raise ValueError(f"Not a number: {text!r}")
    return value


def percent(text: str | None) -> Decimal | None:
    return money(text) if text and "%" in text else None


def required_day(text: date | str | None) -> date:
    """`day` for a date the document must have; the statement is rejected without it."""
    parsed = day(text)
    if parsed is None:
        raise ValueError(f"Not a date: {text!r}")
    return parsed


def day(text: date | str | None) -> date | None:
    """'12-Feb-2028', '13-Nov-2026 8:41 AM', '12/02/2028', '2028-02-12', '9th December 2024'; a date is
    returned as it is."""
    if isinstance(text, date):
        return text
    if not text:
        return None
    cleaned = text.strip().lstrip("₹").strip()
    token = cleaned.split(" ")[0]
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d-%b-%y", "%d-%m-%y"):
        try:
            return datetime.strptime(token, fmt).date()
        except ValueError:
            continue
    # "9th December 2024", "21st Jun 2025"
    if m := re.match(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+),?\s+(\d{4})", cleaned):
        for fmt in ("%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(" ".join(m.groups()), fmt).date()
            except ValueError:
                continue
    return None
