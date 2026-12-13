"""Parser registry. Each email source names a parser; parsers turn one email into domain records.

Until a parser is registered here, emails for its source are recorded as `pending` and processed later.
"""

from app.parsers import amazon_pay, bank, cas, nps, wint
from app.parsers.base import ParseContext, Parser, PasswordRequiredError

__all__ = ["PARSERS", "ParseContext", "Parser", "PasswordRequiredError"]

PARSERS: dict[str, Parser] = {
    "cas": Parser(cas.VERSION, cas.parse),
    "wint": Parser(wint.VERSION, wint.parse),
    "nps": Parser(nps.VERSION, nps.parse),
    "bank_alert": Parser(bank.VERSION, bank.parse),
    "amazon_pay": Parser(amazon_pay.VERSION, amazon_pay.parse),
}
