"""Bank and card alert emails → cash transactions. Rules first: one template per bank alert layout.

See docs/design/05-bank-alerts.md. An email that looks like a transaction but matches no template fails
with `UnknownTemplateError`, so it shows up for review and is re-parsed when a template is added
(bump VERSION). Everything else (statements, offers, notices, declined transactions) is ignored.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.time import IST
from app.db.enums import AccountKind, InstitutionKind, PaymentMethod
from app.db.models import (
    Account,
    BalanceSnapshot,
    CashTransaction,
    Institution,
    ProcessedEmail,
)
from app.domain import accounts, resolve
from app.ingest.message import FetchedEmail
from app.parsers.base import ParseContext, arrival_time, source_of
from app.parsers.text import lines

VERSION = "11"  # 2-5: SBI, balances, IMPS, UPI credits, CDM, ATM. 6-7: older (2024-25) HDFC layouts. 8: "added to" credits
# 9: RuPay "Paid to", SBI Card reversals, SBI TD closure, more 2025 HDFC layouts
# 10: reused references (NACH UMRN, reversals) no longer drop alerts; an alert sent to two mailboxes is stored once
# 11: SBI NEFT desk (no time: sent late) and YONO transfer emails; a transfer SBI announces twice is stored once

HDFC, SBI, SBI_CARD, ICICI, CUB = (
    "HDFC BANK",
    "STATE BANK OF INDIA",
    "SBI CARD",
    "ICICI BANK",
    "CITY UNION BANK",
)
_AMT = r"(?P<amt>\d[\d,]*(?:\.\d+)?)"


class UnknownTemplateError(ValueError):
    """Looks like a transaction alert, but no template matches it."""


@dataclass(frozen=True, slots=True)
class Template:
    name: str
    bank: str
    account_kind: AccountKind
    pattern: re.Pattern[str]
    date_formats: tuple[str, ...]
    method: PaymentMethod | None = None
    credit: bool | None = None  # fixed direction; None = from the "dir" group
    # Debit-card alerts give the card number, not the account: use the bank's only savings account.
    debit_card: bool = False
    # The email goes out hours after the transaction, so when it arrived is not the transaction's time.
    sent_late: bool = False


def _template(
    name: str,
    bank: str,
    kind: AccountKind,
    pattern: str,
    fmts: tuple[str, ...],
    *,
    method: PaymentMethod | None = None,
    credit: bool | None = None,
    debit_card: bool = False,
    sent_late: bool = False,
) -> Template:
    """A bank alert template, its pattern compiled case-insensitively."""
    return Template(
        name,
        bank,
        kind,
        re.compile(pattern, re.I),
        fmts,
        method=method,
        credit=credit,
        debit_card=debit_card,
        sent_late=sent_late,
    )


TEMPLATES = [
    _template(
        "hdfc_upi",
        HDFC,
        AccountKind.SAVINGS,
        rf"Rs\.?\s*{_AMT} (?:is|has been)(?: successfully)? (?P<dir>debited|credited) (?:from|to) your account"
        r"(?: ending)? \**(?P<acct>\d{4}) (?:towards|by|from) VPA (?P<vpa>\S+)(?: \((?P<cp>[^)]*)\))?"
        r" on (?P<date>\d{2}-\d{2}-\d{2})\.?.*?reference (?:no\.|number)(?: is)?:?\s*(?P<ref>\d{10,})",
        ("%d-%m-%y",),
        method=PaymentMethod.UPI,
    ),
    _template(
        "hdfc_card",
        HDFC,
        AccountKind.CREDIT_CARD,
        rf"Rs\.?\s*{_AMT} (?:is|has been) (?P<dir>debited|credited) (?:from|to) your HDFC Bank Credit Card ending"
        r" (?P<acct>\d{4}) (?:towards|from|by) (?P<cp>.+?) on (?P<date>\d{1,2} \w{3}, ?\d{4})"
        r"(?: at (?P<time>\d{2}:\d{2}(?::\d{2})?))?",
        ("%d %b, %Y", "%d %b,%Y"),
        method=PaymentMethod.CARD,
    ),
    _template(
        "hdfc_prepaid_spend",
        HDFC,
        AccountKind.WALLET,
        rf"You've spent Rs\.?\s*INR {_AMT} on HDFC Bank Prepaid Expense Solution card (?P<acct>\d{{4}})"
        r" At (?P<cp>.+?) On (?P<date>\d{1,2} \w{3}, ?\d{4})(?: (?P<time>\d{1,2}:\d{2} [AP]M))?"
        r".*?balance: Rs\.?\s*INR (?P<bal>\d[\d,]*(?:\.\d+)?)",
        ("%d %b,%Y", "%d %b, %Y"),
        method=PaymentMethod.CARD,
        credit=False,
    ),
    _template(
        "hdfc_prepaid_load",
        HDFC,
        AccountKind.WALLET,
        rf"INR {_AMT} loaded on HDFC Bank Prepaid Card (?P<acct>\d{{4}}) on (?P<date>\d{{1,2}} \w{{3}}, ?\d{{4}})"
        r"(?: (?P<time>\d{1,2}:\d{2} [AP]M))?.*?Bal: INR (?P<bal>\d[\d,]*(?:\.\d+)?)",
        ("%d %b,%Y", "%d %b, %Y"),
        credit=True,
    ),
    _template(
        "hdfc_account",
        HDFC,
        AccountKind.SAVINGS,
        rf"Rs\.?\s*{_AMT} has been (?P<dir>debited|credited) (?:from|to) HDFC Bank Account Number X*(?P<acct>\d{{4}})"
        r" (?:towards|by|from) (?P<cp>.+?)\s+(?:with (?P<refkind>UMRN|UTR|reference(?: no\.?)?) (?P<ref>\S+)\s+)?"
        r"on (?P<date>\d{2}-\w{3}-\d{4})",
        ("%d-%b-%Y",),
    ),
    # Older HDFC layouts (2024-25).
    _template(
        "hdfc_upi_old",
        HDFC,
        AccountKind.SAVINGS,
        rf"Rs\.?\s*{_AMT} (?:has been (?P<dir>debited) from account|is successfully (?P<dir2>credited) to your account)"
        r" \**(?P<acct>\d{4}) (?:to|by) VPA (?P<vpa>\S+) ?(?P<cp>.*?) on (?P<date>\d{2}-\d{2}-\d{2})\.?"
        r".*?reference number is (?P<ref>\d{10,})",
        ("%d-%m-%y",),
        method=PaymentMethod.UPI,
    ),
    _template(
        "hdfc_rupay_upi",
        HDFC,
        AccountKind.CREDIT_CARD,
        rf"Rs\.?\s*{_AMT} has been debited from your HDFC Bank RuPay Credit Card X*(?P<acct>\d{{4}})"
        r" to (?P<vpa>\S+@\S+) ?(?P<cp>.*?) on (?P<date>\d{2}-\d{2}-\d{2})\.?.*?reference number is (?P<ref>\d{10,})",
        ("%d-%m-%y",),
        method=PaymentMethod.UPI,
        credit=False,
    ),
    _template(
        "hdfc_imps_old",
        HDFC,
        AccountKind.SAVINGS,
        rf"Your A/c x*(?P<acct>\d{{4}}) is (?P<dir>debited|credited) for INR {_AMT} on (?P<date>\d{{2}}-\d{{2}}-\d{{2}})"
        r" and (?P<cp>A/c x*\d+) is (?:credited|debited)\.? \((?P<via>IMPS|NEFT|RTGS) Ref No\.? (?P<ref>\d+)\)\.?"
        r"(?: Available balance is INR (?P<bal>\d[\d,]*(?:\.\d+)?))?",
        ("%d-%m-%y",),
    ),
    _template(
        "hdfc_debit_card",
        HDFC,
        AccountKind.SAVINGS,
        rf"Rs\.?\s*{_AMT} is debited from your HDFC Bank Debit Card ending (?P<acct>\d{{4}}) at (?P<cp>.+?)"
        r" on (?P<date>\d{1,2} \w{3}, ?\d{4})(?: at (?P<time>\d{2}:\d{2}:\d{2}))?",
        ("%d %b, %Y", "%d %b,%Y"),
        method=PaymentMethod.CARD,
        credit=False,
        debit_card=True,
    ),
    _template(
        "hdfc_debit_card_old",
        HDFC,
        AccountKind.SAVINGS,
        rf"HDFC Bank Debit Card ending (?:with )?(?P<acct>\d{{4}}) for Rs\.? ?{_AMT} at (?P<cp>.+?)"
        r" on (?P<date>\d{2}-\d{2}-\d{4})(?: (?P<time>\d{2}:\d{2}:\d{2}))?\.?"
        r"(?:.*?available balance on your card is Rs\.? ?(?P<bal>\d[\d,]*(?:\.\d+)?))?",
        ("%d-%m-%Y",),
        method=PaymentMethod.CARD,
        credit=False,
        debit_card=True,
    ),
    _template(
        "hdfc_amount_alert_old",
        HDFC,
        AccountKind.SAVINGS,
        rf"The amount (?P<dir>\S+) is INR {_AMT} (?:in|from) your account X*(?P<acct>\d{{4}}) on (?P<date>\d{{2}}-\w{{3}}-\d{{4}})"
        r" on account of (?P<cp>.+?) Your A/c is at HDFC Bank.*?Available balance is INR (?P<bal>\d[\d,]*(?:\.\d+)?)",
        ("%d-%b-%Y",),
    ),
    _template(
        "hdfc_neft_credit_old",
        HDFC,
        AccountKind.SAVINGS,
        # 2025-26 alerts say "added to" / "deposited in" ... "from" instead of "credited to" ... "by".
        rf"{_AMT} has been successfully (?:credited|added|deposited) (?:to|in) your (?:account|A/c) ending X*(?P<acct>\d{{4}})"
        r" (?:by|from) (?P<cp>.+?) on (?P<date>\d{2}-\w{3}-\d{4})\.?"
        r"(?:.*?available balance (?:in your account )?is (?:Rs\.? ?)?(?:INR )?(?P<bal>\d[\d,]*(?:\.\d+)?))?",
        ("%d-%b-%Y",),
        credit=True,
    ),
    _template(
        "hdfc_rupay_upi_v2",
        HDFC,
        AccountKind.CREDIT_CARD,
        rf"Rs\.?\s*{_AMT} is debited from your HDFC Bank RuPay Credit Card ending (?P<acct>\d{{4}}) and credited to"
        r" VPA (?P<vpa>\S+)(?: \((?P<cp>[^)]*)\))? on (?P<date>\d{1,2} \w{3}, ?\d{4})\.?"
        r".*?reference no\.?:? ?(?P<ref>\d{10,})",
        ("%d %b, %Y", "%d %b,%Y"),
        method=PaymentMethod.UPI,
        credit=False,
    ),
    _template(
        "hdfc_upi_credit",
        HDFC,
        AccountKind.SAVINGS,
        rf"Rs\.?\s*{_AMT} has been successfully credited to your HDFC Bank account ending in (?P<acct>\d{{4}})\.?"
        r" Transaction Details: a\. Date: (?P<date>\d{2}-\d{2}-\d{2}) b\. Sender: (?P<cp>.+?) \(VPA: (?P<vpa>[^)]+)\)"
        r"(?:.*?Reference (?:Number|No\.?):?\s*(?P<ref>\d{10,}))?",
        ("%d-%m-%y",),
        method=PaymentMethod.UPI,
        credit=True,
    ),
    _template(
        "hdfc_netbanking_debit",
        HDFC,
        AccountKind.SAVINGS,
        rf"Rs\.?\s*{_AMT} has been debited from your Account number X*(?P<acct>\d{{4}}) for (?P<cp>.+?)\.(?=\s|$)",
        (),
        method=PaymentMethod.NETBANKING,
        credit=False,
    ),
    _template(
        "hdfc_account_credit",
        HDFC,
        AccountKind.SAVINGS,
        rf"Your account X*(?P<acct>\d{{4}}) is (?P<dir>credited|debited) with INR {_AMT} on (?P<date>\d{{2}}/\d{{2}}/\d{{2}})"
        r"(?: at (?P<time>\d{2}:\d{2}:\d{2}))? at (?P<cp>.+?)\.? Your available balance is INR (?P<bal>\d[\d,]*(?:\.\d+)?)",
        ("%d/%m/%y",),
    ),
    _template(
        "hdfc_debit_card_atm",
        HDFC,
        AccountKind.SAVINGS,
        rf"HDFC Bank Debit Card ending (?P<acct>\d{{4}}) for ATM withdrawal for Rs\.? ?{_AMT} in (?P<cp>.+?)"
        r" on (?P<date>\d{2}-\d{2}-\d{4})(?: (?P<time>\d{2}:\d{2}:\d{2}))?\.?"
        r"(?:.*?total available balance on your card is Rs\.? ?(?P<bal>\d[\d,]*(?:\.\d+)?))?",
        ("%d-%m-%Y",),
        method=PaymentMethod.ATM,
        credit=False,
        debit_card=True,
    ),
    _template(
        "hdfc_transfer",
        HDFC,
        AccountKind.SAVINGS,
        rf"INR {_AMT} has been (?P<dir>debited|credited) (?:from|to) your account ending x*(?P<acct>\d{{4}})"
        r" on (?P<date>\d{2}-\d{2}-\d{2}) and (?:credited to|debited from) (?P<cp>the account ending x*\d+)"
        r" via (?P<via>\w+)(?:.*?Available Balance: INR (?P<bal>\d[\d,]*(?:\.\d+)?))?",
        ("%d-%m-%y",),
    ),
    _template(
        "hdfc_deposit",
        HDFC,
        AccountKind.SAVINGS,
        rf"Amount received: INR {_AMT} Account: X*(?P<acct>\d{{4}}) Date: (?P<date>\d{{2}}-\w{{3}}-\d{{4}})"
        r"(?: Reference Details: (?P<cp>.+?))? Available Balance: INR (?P<bal>\d[\d,]*(?:\.\d+)?)",
        ("%d-%b-%Y",),
        credit=True,
    ),
    _template(
        "hdfc_rupay_upi_v3",
        HDFC,
        AccountKind.CREDIT_CARD,
        rf"Rs\.?\s*{_AMT} has been debited from your RuPay Credit Card \(ending (?P<acct>\d{{4}})\)"
        r" Paid to (?P<vpa>\S+) Date: (?P<date>\d{2}-\d{2}-\d{2}) UPI Transaction Reference Number: (?P<ref>\d{10,})",
        ("%d-%m-%y",),
        method=PaymentMethod.UPI,
        credit=False,
    ),
    _template(
        "hdfc_upi_to_account_old",
        HDFC,
        AccountKind.SAVINGS,
        rf"Rs\.?\s*{_AMT} has been debited from account \**(?P<acct>\d{{4}}) to (?P<cp>account \**\d+)"
        r" on (?P<date>\d{2}-\d{2}-\d{2})\..*?reference number is (?P<ref>\d{10,})",
        ("%d-%m-%y",),
        method=PaymentMethod.UPI,
        credit=False,
    ),
    _template(
        "hdfc_debit_to_old",
        HDFC,
        AccountKind.SAVINGS,
        rf"Rs\.?\s*INR {_AMT} is debited from your account ending X*(?P<acct>\d{{4}}) and credited to (?P<cp>.+?)"
        r" on (?P<date>\d{2}-\w{3}-\d{4})(?:.*?available balance is Rs\.? ?INR (?P<bal>\d[\d,]*(?:\.\d+)?))?",
        ("%d-%b-%Y",),
        credit=False,
    ),
    _template(
        "sbi_account",
        SBI,
        AccountKind.SAVINGS,
        rf"Your A/C X*(?P<acct>\d{{4,}}) has (?:a )?(?P<dir>credit|debit) (?:for|by) (?P<cp>.+?) of Rs\.? ?{_AMT}"
        r" on (?P<date>\d{2}/\d{2}/\d{2})\.? Avl Bal Rs\.? ?(?P<bal>\d[\d,]*(?:\.\d+)?)",
        ("%d/%m/%y",),
    ),
    _template(
        "sbi_account_transfer",
        SBI,
        AccountKind.SAVINGS,
        rf"Your A/C X*(?P<acct>\d{{4,}}) (?P<dir>Debited|Credited) INR {_AMT} on (?P<date>\d{{2}}/\d{{2}}/\d{{2}})"
        r"\s*-?\s*(?P<cp>.+?)\.? Avl Bal(?:ance)? INR (?P<bal>\d[\d,]*(?:\.\d+)?)",
        ("%d/%m/%y",),
    ),
    _template(
        "sbi_card",
        SBI_CARD,
        AccountKind.CREDIT_CARD,
        rf"Rs\.?\s*{_AMT} spent on your (?:Add-on )?SBI Credit Card (?:ending(?: with)? |X*)(?P<acct>\d{{4}}) at (?P<cp>.+?)"
        r" on (?P<date>\d{2}[-/]\d{2}[-/]\d{2})(?: via (?P<via>\w+))?(?: \(Ref No\. (?P<ref>\d+)\))?",
        ("%d-%m-%y", "%d/%m/%y"),
        credit=False,
    ),
    _template(
        "sbi_account_closure",
        SBI,
        AccountKind.SAVINGS,
        rf"Your A/C X*(?P<acct>\d{{4,}}) (?P<dir>Credited|Debited)\. INR {_AMT} on (?P<date>\d{{2}}/\d{{2}}/\d{{2}})"
        r" on account of (?P<cp>.+?)\.\s*-\s*SBI",
        ("%d/%m/%y",),
    ),
    _template(
        "sbi_card_reversal",
        SBI_CARD,
        AccountKind.CREDIT_CARD,
        rf"Rs\.?\s*{_AMT} has been credited to your credit card ending with (?P<acct>\d{{4}}) as reversal of UPI trxn\.?"
        r" dated (?P<date>\d{2}-\d{2}-\d{2}) at (?P<cp>.+?) \(UPI Ref No\.? (?P<ref>\d+)\)",
        ("%d-%m-%y",),
        method=PaymentMethod.UPI,
        credit=True,
    ),
    # SBI's NEFT desk (neftinfo.itps@) and YONO (yonobysbi@) send a table of labels and values. The gap
    # before the first label is bounded, so a long body is not scanned again from every "YONO SBI".
    _template(
        "sbi_neft_credit",
        SBI,
        AccountKind.SAVINGS,
        rf"credited for NEFT\b.{{0,300}}?Credited to Your A/c:? X*(?P<acct>\d{{4,}}) Amount:? (?:INR|Rs\.?) ?{_AMT}"
        r" UTR No\.?:? (?P<ref>\S+) Date:? (?P<date>\d{2}/\d{2}/\d{4}) Sent by:?(?: (?P<cp>.+?))? Sender Bank",
        ("%d/%m/%Y",),
        method=PaymentMethod.NEFT,
        credit=True,
        sent_late=True,
    ),
    _template(
        "sbi_neft_debit",
        SBI,
        AccountKind.SAVINGS,
        r"NEFT transaction originated by you\b.{0,300}?A/c Debited:? X*(?P<acct>\d{4,}) Date:? (?P<date>\d{2}/\d{2}/\d{4})"
        r" UTR No\.?:? (?P<ref>\S+) Beneficiary Name:?(?: (?P<cp>.+?))? Beneficiary A/c No\.?:? \S+"
        rf" Bank IFSC:? \S+ Amount Remitted:? (?:INR|Rs\.?) ?{_AMT}",
        ("%d/%m/%Y",),
        method=PaymentMethod.NEFT,
        credit=False,
        sent_late=True,
    ),
    _template(
        "sbi_yono_transfer",
        SBI,
        AccountKind.SAVINGS,
        rf"YONO SBI\b.{{0,300}}?Transaction Status:? Successful Amount:? (?:Rs\.?|INR) ?{_AMT}"
        r" Transaction Number:? (?P<ref>\w+) Date of Transaction:? (?P<date>\d{2}\.\d{2}\.(?:\d{4}|\d{2}))"
        r" Debit account:? [Xx*]*(?P<acct>\d{4,}) Beneficiary Name:?(?: (?P<cp>.+?))? Beneficiary Account Number",
        ("%d.%m.%y", "%d.%m.%Y"),
        credit=False,
    ),
    _template(
        "cub_account",
        CUB,
        AccountKind.SAVINGS,
        rf"(?:Savings|Current) No X*(?P<acct>\d+) (?P<dir>debited|credited) with INR {_AMT} towards (?P<cp>.+?)"
        r" on (?P<date>\d{2}-\w{3}-\d{4})\.?\s*Avl Bal (?P<bal>\d[\d,]*(?:\.\d+)?)",
        ("%d-%b-%Y",),
    ),
    _template(
        "icici_account",
        ICICI,
        AccountKind.SAVINGS,
        rf"Your ICICI Bank Account X*(?P<acct>\d{{3,4}}) has been (?P<dir>credited|debited) with INR {_AMT}"
        r" on (?P<date>\d{2}-\w{3}-\d{2})\.(?: Info: (?P<cp>.+?)\.(?=\s|$))?(?: The Available Balance is INR"
        r" (?P<bal>\d[\d,]*(?:\.\d+)?))?",
        ("%d-%b-%y",),
    ),
]

# Balance-only alerts: no transaction, but a dated balance (useful for net worth and reconciliation).
_BALANCE_ONLY = [
    (
        HDFC,
        re.compile(
            r"available balance in your account ending X*(?P<acct>\d{4}) is Rs\.? ?(?:INR )?"
            r"(?P<bal>\d[\d,]*(?:\.\d+)?) as of (?P<date>\d{2}-\w{3}-\d{2})",
            re.I,
        ),
        "%d-%b-%y",
    ),
]

_CREDIT_WORD = re.compile(r"credit|deposit|receiv", re.I)
_LOOKS_LIKE_TXN = re.compile(r"\b(debit|debited|credited|spent|loaded on|credit(?! card))\b", re.I)
_HAS_AMOUNT = re.compile(r"(?:Rs\.?|INR)\s*\d", re.I)
# Known non-transaction mails that still mention amounts. Kept narrow: a miss only means "review".
_IGNORED_SUBJECTS = re.compile(
    r"declined|statement|application|standing instruction|repo rate|clarification|extension|"
    r"important update|updates to|update about|unsuccessful|exclusive banking",
    re.I,
)
_METHOD_HINTS: list[tuple[re.Pattern[str], PaymentMethod]] = [
    (re.compile(r"\bATM\b", re.I), PaymentMethod.ATM),
    (re.compile(r"\bNEFT\b", re.I), PaymentMethod.NEFT),
    (re.compile(r"\bIMPS\b", re.I), PaymentMethod.IMPS),
    (re.compile(r"\bRTGS\b", re.I), PaymentMethod.RTGS),
    (re.compile(r"\bUPI\b", re.I), PaymentMethod.UPI),
    (re.compile(r"\bUMRN\b|\bNACH\b|\bACH\b", re.I), PaymentMethod.NACH),
    (re.compile(r"Cash Deposit", re.I), PaymentMethod.CASH),
]


@dataclass(frozen=True, slots=True)
class Alert:
    template: str
    bank: str
    account_kind: AccountKind
    account_suffix: str
    amount: Decimal  # signed: < 0 money left the account
    on: date
    at: datetime | None  # the time in the alert, else when the email arrived (if on that day)
    counterparty: str | None
    vpa: str | None
    reference: str | None
    method: PaymentMethod | None
    balance: Decimal | None
    sentence: str
    debit_card: bool = False


def parse(email: FetchedEmail, ctx: ParseContext) -> bool:
    alert = read_alert(email)
    if alert is not None:
        _store(ctx, email, alert)
        return True
    if (balance := read_balance(email)) is not None:
        _store_balance(ctx, *balance)
        return True
    return False


def read_alert(email: FetchedEmail) -> Alert | None:
    """The transaction in an alert email, None if it is not a transaction alert."""
    text = " ".join(lines(email.text, email.html))
    for template in TEMPLATES:
        if m := template.pattern.search(text):
            return _alert(template, m, email.received_at)
    if any(pattern.search(text) for _, pattern, _ in _BALANCE_ONLY):
        return None
    if (
        _LOOKS_LIKE_TXN.search(text)
        and _HAS_AMOUNT.search(text)
        and not _IGNORED_SUBJECTS.search(email.subject)
    ):
        raise UnknownTemplateError
    return None


def _alert(template: Template, m: re.Match[str], received_at: datetime) -> Alert:
    g: Callable[[str], str | None] = lambda k: (m.groupdict().get(k) or "").strip() or None  # noqa: E731
    direction = g("dir") or g("dir2") or ""
    # "credited", "credit", "deposited", "received" vs "debited", "withdrawn", ...
    credit = template.credit if template.credit is not None else bool(_CREDIT_WORD.search(direction))
    amount = Decimal((g("amt") or "0").replace(",", "").rstrip("."))
    # Templates without a date in the text use the day the email arrived (in India).
    on = (
        _date(g("date") or "", template.date_formats)
        if template.date_formats
        else received_at.astimezone(IST).date()
    )
    counterparty = g("cp")
    hint_text = f"{counterparty or ''} {g('via') or ''}"
    method = template.method or next((pm for rx, pm in _METHOD_HINTS if rx.search(hint_text)), None)
    if method is None and template.account_kind == AccountKind.CREDIT_CARD:
        method = PaymentMethod.CARD
    balance = g("bal")
    return Alert(
        template=template.name,
        bank=template.bank,
        account_kind=template.account_kind,
        account_suffix=(g("acct") or "")[-4:],
        amount=amount if credit else -amount,
        on=on,
        at=_time(on, g("time")) or (None if template.sent_late else arrival_time(on, received_at)),
        counterparty=counterparty,
        vpa=g("vpa"),
        reference=g("ref"),
        method=method,
        balance=Decimal(balance.replace(",", "").rstrip(".")) if balance else None,
        sentence=m.group(0)[:1000],
        debit_card=template.debit_card,
    )


def _date(text: str, formats: tuple[str, ...]) -> date:
    for fmt in formats:
        try:
            return datetime.strptime(" ".join(text.split()), fmt).date()
        except ValueError:
            continue
    raise ValueError("Unrecognised alert date")


def _time(on: date, text: str | None) -> datetime | None:
    if not text:
        return None
    for fmt in ("%H:%M:%S", "%H:%M", "%I:%M %p"):
        try:
            t = datetime.strptime(text, fmt).time()
            return datetime.combine(on, t, tzinfo=IST)
        except ValueError:
            continue
    return None


def read_balance(email: FetchedEmail) -> tuple[str, str, datetime, Decimal] | None:
    """(bank, account suffix, as of, balance) from a balance-only alert."""
    text = " ".join(lines(email.text, email.html))
    for bank_name, pattern, fmt in _BALANCE_ONLY:
        if m := pattern.search(text):
            on = datetime.strptime(m.group("date"), fmt).date()
            # The balance is "as of" that day: record it at the end of the day in India.
            as_of = datetime.combine(on, time(23, 59, 59), tzinfo=IST)
            return bank_name, m.group("acct")[-4:], as_of, Decimal(m.group("bal").replace(",", ""))
    return None


def _account(ctx: ParseContext, bank_name: str, kind: AccountKind, suffix: str) -> int:
    s = ctx.session
    bank = resolve.institution(s, bank_name, InstitutionKind.BANK)
    label = {AccountKind.CREDIT_CARD: "Credit Card", AccountKind.WALLET: "Prepaid Card"}.get(kind, "A/c")
    account = resolve.account(
        s,
        kind=kind,
        identifier=suffix,
        name=f"{bank.name.title()} {label} ••{suffix}",
        owner_id=accounts.mailbox_owner(s, ctx.mailbox_id),
        institution_id=bank.id,
    )
    return account.id


def _store_balance(ctx: ParseContext, bank_name: str, suffix: str, as_of: datetime, balance: Decimal) -> None:
    account_id = _account(ctx, bank_name, AccountKind.SAVINGS, suffix)
    ctx.session.execute(
        insert(BalanceSnapshot)
        .values(
            account_id=account_id,
            as_of=as_of,
            balance=balance,
            source=source_of(ctx.source_ref),
            source_ref=ctx.source_ref,
        )
        .on_conflict_do_nothing()
    )


def _debit_card_account(ctx: ParseContext, bank_name: str, card_suffix: str) -> int:
    """The savings account the card is linked to (`details.debit_cards`), else the bank's only savings
    account (or the only one whose alerts arrive in the same mailbox), else a separate account for the
    card. A card matched by mailbox is remembered on the account."""
    s = ctx.session
    savings = (
        select(Account)
        .join(Institution, Account.institution_id == Institution.id)
        .where(Institution.name == bank_name, Account.kind == AccountKind.SAVINGS)
    )
    linked = s.scalars(savings.where(Account.details.contains({"debit_cards": [card_suffix]}))).first()
    if linked is not None:
        return linked.id
    candidates = s.scalars(savings.where(~Account.identifier.startswith("card-"))).all()
    if len(candidates) == 1:
        return candidates[0].id
    if ctx.mailbox_id is not None:
        boxes = accounts.mailboxes_of(s, [a.id for a in candidates])
        same_box = [a for a in candidates if ctx.mailbox_id in boxes.get(a.id, set())]
        if len(same_box) == 1:
            account = same_box[0]
            account.details = {
                **account.details,
                "debit_cards": sorted({*account.details.get("debit_cards", []), card_suffix}),
            }
            s.flush()
            return account.id
    return _account(ctx, bank_name, AccountKind.SAVINGS, f"card-{card_suffix}")


# One alert sent to two mailboxes (e.g. a card's holder and add-on holder) arrives within seconds, and so
# do two emails about one transaction.
_SAME_ALERT_WINDOW = timedelta(minutes=5)


def _sent_to_another_mailbox(ctx: ParseContext, account_id: int, alert: Alert, received_at: datetime) -> bool:
    """Alerts without a reference are told apart by their email, so the copy that reached another mailbox
    would be stored again. Deleted transactions count, so a deleted one does not come back."""
    if alert.reference or ctx.mailbox_id is None:
        return False
    other = ctx.session.scalar(
        select(CashTransaction.id)
        .join(
            ProcessedEmail,
            func.concat(ProcessedEmail.account_id, ":", ProcessedEmail.gmail_id)
            == CashTransaction.source_ref,
        )
        .where(
            CashTransaction.account_id == account_id,
            CashTransaction.occurred_on == alert.on,
            CashTransaction.amount == alert.amount,
            CashTransaction.counterparty.is_not_distinct_from(alert.counterparty),
            CashTransaction.reference.is_(None),
            ProcessedEmail.account_id != ctx.mailbox_id,
            ProcessedEmail.received_at.between(
                received_at - _SAME_ALERT_WINDOW, received_at + _SAME_ALERT_WINDOW
            ),
        )
        .limit(1)
    )
    return other is not None


def _announced_in_another_email(session: Session, account_id: int, alert: Alert) -> bool:
    """SBI can announce one transfer in two emails about a minute apart: YONO's, which has a reference, and
    the account alert, which has none. The one read second is not stored (two equal transfers made within
    minutes still give two transactions, both from the kind read first). The stored time is when the email
    arrived; an alert without one (it arrived after its day, or is a NEFT desk email) is always stored.
    Deleted transactions count."""
    if alert.bank != SBI or alert.at is None:
        return False
    other = session.scalar(
        select(CashTransaction.id)
        .where(
            CashTransaction.account_id == account_id,
            CashTransaction.occurred_on == alert.on,
            CashTransaction.amount == alert.amount,
            CashTransaction.reference.is_(None)
            if alert.reference
            else CashTransaction.reference.is_not(None),
            CashTransaction.occurred_at.between(alert.at - _SAME_ALERT_WINDOW, alert.at + _SAME_ALERT_WINDOW),
        )
        .limit(1)
    )
    return other is not None


def _store(ctx: ParseContext, email: FetchedEmail, alert: Alert) -> None:
    s: Session = ctx.session
    if alert.debit_card:
        account_id = _debit_card_account(ctx, alert.bank, alert.account_suffix)
    else:
        account_id = _account(ctx, alert.bank, alert.account_kind, alert.account_suffix)
    if not (
        _sent_to_another_mailbox(ctx, account_id, alert, email.received_at)
        or _announced_in_another_email(s, account_id, alert)
    ):
        _store_transaction(ctx, account_id, alert)
    if alert.balance is not None:
        s.execute(
            insert(BalanceSnapshot)
            .values(
                account_id=account_id,
                as_of=email.received_at.astimezone(UTC),
                balance=alert.balance,
                source=source_of(ctx.source_ref),
                source_ref=ctx.source_ref,
            )
            .on_conflict_do_nothing()
        )


def _store_transaction(ctx: ParseContext, account_id: int, alert: Alert) -> None:
    s: Session = ctx.session
    who = alert.counterparty or alert.vpa
    verb = "from" if alert.amount > 0 else "to"
    row = {
        "account_id": account_id,
        "occurred_on": alert.on,
        "occurred_at": alert.at,
        "amount": alert.amount,
        "description": f"{(alert.method or 'txn').upper()} {verb} {who}"[:500] if who else alert.template,
        "raw_description": alert.sentence,
        "counterparty": alert.counterparty,
        "counterparty_vpa": alert.vpa,
        "payment_method": alert.method,
        "reference": alert.reference,
        "balance_after": alert.balance,
        "source": source_of(ctx.source_ref),
        "source_ref": ctx.source_ref,
    }
    # A bank reference identifies the transaction across sources; otherwise the email does.
    key = f"ref:{alert.reference}" if alert.reference else f"gmail:{ctx.source_ref}"
    if _insert(s, row | {"dedupe_key": key}) or not alert.reference:
        return
    # Some references are reused (a monthly NACH mandate's UMRN, the UPI reference of a reversal): a stored
    # row with another date or amount means this is a different transaction, so its key says which.
    stored = s.execute(
        select(CashTransaction.occurred_on, CashTransaction.amount).where(
            CashTransaction.account_id == account_id, CashTransaction.dedupe_key == key
        )
    ).one()
    if tuple(stored) != (alert.on, alert.amount):
        _insert(s, row | {"dedupe_key": f"{key}:{alert.on.isoformat()}:{alert.amount}"})


def _insert(session: Session, row: dict[str, object]) -> bool:
    """Add the transaction; False if one with the same account and dedupe key is already stored."""
    stmt = insert(CashTransaction).values(row).on_conflict_do_nothing().returning(CashTransaction.id)
    return session.scalar(stmt) is not None
