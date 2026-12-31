"""Bank alert tests: one synthetic email per template, copying real layouts (values made up)."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.crypto import Cipher
from app.core.time import IST
from app.db.models import (
    Account,
    BalanceSnapshot,
    CashTransaction,
    EmailSource,
    GmailAccount,
    Person,
    ProcessedEmail,
)
from app.ingest.message import FetchedEmail
from app.parsers import ParseContext, bank


def email(subject: str, *rows: str, gmail_id: str = "m1") -> FetchedEmail:
    body = (
        "<html><head><style>.td{padding:0}</style></head><body><table>"
        + "".join(f"<tr><td>{r}</td></tr>" for r in ("Dear Customer,", *rows))
        + "</table></body></html>"
    )
    return FetchedEmail(
        gmail_id, datetime(2026, 11, 20, 5, 0, tzinfo=UTC), "alerts@bank.example", subject, "", body
    )


YONO_TRANSFER = email(
    "Transaction Successful",
    "Thank you for using YONO SBI for",
    "Fund Transfer",
    "The transaction details are as follows:",
    "Description",
    "Details",
    "Transaction Status",
    "Successful",
    "Amount",
    "Rs.5,000.00",
    "Transaction Number",
    "123456789",
    "Date of Transaction",
    "20.11.26",
    "Debit account",
    "x3456",
    "Beneficiary Name",
    "A FRIEND",
    "Beneficiary Account Number",
    "x9876",
    "Reach Us at:",
)

CASES = [
    (
        email(
            "❗  You have done a UPI txn. Check details!",
            "Rs.250.50 is debited from your account ending 4321 towards VPA *****shop@ptyes (KABEER STORES) on 19-11-26.",
            "UPI transaction reference no.: 634512987654.",
        ),
        (
            "hdfc_upi",
            "savings",
            "4321",
            Decimal("-250.50"),
            date(2026, 11, 19),
            "KABEER STORES",
            "634512987654",
            "upi",
            None,
        ),
    ),
    (
        email(
            "A payment was made using your Credit Card",
            "We would like to inform you that",
            "Rs. 1499.00",
            "has been debited from your HDFC Bank Credit Card ending",
            "7788",
            "towards",
            "SAMPLE SILKS STORE",
            "on",
            "18 Oct, 2026 at 19:05:11",
            ".",
        ),
        (
            "hdfc_card",
            "credit_card",
            "7788",
            Decimal("-1499.00"),
            date(2026, 10, 18),
            "SAMPLE SILKS STORE",
            None,
            "card",
            None,
        ),
    ),
    (
        email(
            "Update on your HDFC Bank Prepaid Expense Solution",
            "You've spent Rs.INR 120 on HDFC Bank Prepaid Expense Solution card 2212 At SAMPLE SWEETS RESTAURANT  On 12 Nov,2026 01:23 PM",
            "Food wallet balance: Rs. INR 2380.50",
        ),
        (
            "hdfc_prepaid_spend",
            "wallet",
            "2212",
            Decimal(-120),
            date(2026, 11, 12),
            "SAMPLE SWEETS RESTAURANT",
            None,
            "card",
            Decimal("2380.50"),
        ),
    ),
    (
        email(
            "Alert! Funds loaded!",
            "INR 2200.0 loaded on HDFC Bank Prepaid Card 2212 on 30 Nov,2026 09:10 AM IST",
            "Bal: INR 4580.50",
        ),
        (
            "hdfc_prepaid_load",
            "wallet",
            "2212",
            Decimal("2200.0"),
            date(2026, 11, 30),
            None,
            None,
            None,
            Decimal("4580.50"),
        ),
    ),
    (
        email(
            "Account update for your HDFC Bank A / c",
            "Rs.25000.00  has been debited from HDFC Bank Account Number XXXXXXXXXX4321 towards UNION BANK OF INDIA/1234567890  with UMRN HDFC0000000000000001  on 13-Nov-2026.",
        ),
        (
            "hdfc_account",
            "savings",
            "4321",
            Decimal(-25000),
            date(2026, 11, 13),
            "UNION BANK OF INDIA/1234567890",
            "HDFC0000000000000001",
            None,
            None,
        ),
    ),
    (
        email(
            "❗ New Deposit Alert: Check your A/c balance now!",
            "Amount received: INR 1,50,000.00",
            "Account: XX4321",
            "Date: 30-OCT-2026",
            "Reference Details: ACME INDIA PRIVATE LIMITED-Salary-10",
            "Available Balance: INR 2,10,500.75",
        ),
        (
            "hdfc_deposit",
            "savings",
            "4321",
            Decimal(150000),
            date(2026, 10, 30),
            "ACME INDIA PRIVATE LIMITED-Salary-10",
            None,
            None,
            Decimal("210500.75"),
        ),
    ),
    (
        email(
            "CBSSBI ALERT",
            "Greetings from SBI ! Your A/C XXXXX123456 has credit for NEFT ACME of Rs 12,500.00 on 07/10/26. Avl Bal Rs 1,02,000.00.-SBI",
        ),
        (
            "sbi_account",
            "savings",
            "3456",
            Decimal(12500),
            date(2026, 10, 7),
            "NEFT ACME",
            None,
            "neft",
            Decimal(102000),
        ),
    ),
    (
        email(
            "CBSSBI ALERT",
            "Greetings from SBI ! Your A/C XXXXX123456 Debited INR 5,000.00 on 25/10/26 -Transferred to Ms. TEST. Avl Balance INR 97,000.00-SBI",
        ),
        (
            "sbi_account_transfer",
            "savings",
            "3456",
            Decimal(-5000),
            date(2026, 10, 25),
            "Transferred to Ms. TEST",
            None,
            None,
            Decimal(97000),
        ),
    ),
    (
        email(
            "Transaction Alert from SBI Card",
            "Rs.45.00 spent on your SBI Credit Card ending with 9988 at TEA STALL on 12-11-26 via UPI (Ref No. 531612345678). Trxn. not done by you? Report at sbicard.com/Dispute .",
        ),
        (
            "sbi_card",
            "credit_card",
            "9988",
            Decimal(-45),
            date(2026, 11, 12),
            "TEA STALL",
            "531612345678",
            "upi",
            None,
        ),
    ),
    (
        email(
            "CUB Transaction Alert",
            "Savings No XXXXXXXX12 debited with INR 2000.00 towards TO ATM WDL:RR NO:123:CUBFI-CHENNAI on 01-OCT-2026.Avl Bal 15000.00",
        ),
        (
            "cub_account",
            "savings",
            "12",
            Decimal(-2000),
            date(2026, 10, 1),
            "TO ATM WDL:RR NO:123:CUBFI-CHENNAI",
            None,
            "atm",
            Decimal(15000),
        ),
    ),
    (
        email(
            "Transaction alert for your ICICI Bank account",
            "Your ICICI Bank Account XX123 has been credited with INR 512 on 30-Sep-26. Info: XX123:Int.Pd:01-07-2026 to 30-09-2026.",
        ),
        (
            "icici_account",
            "savings",
            "123",
            Decimal(512),
            date(2026, 9, 30),
            "XX123:Int.Pd:01-07-2026 to 30-09-2026",
            None,
            None,
            None,
        ),
    ),
    (
        email(
            "NEFT Transaction",
            "Thank you for banking with State Bank of India.",
            "Your account has been credited for NEFT received as per the details given below",
            "Credited to Your A/c:",
            "XX3456",
            "Amount:",
            "INR 12,500.00",
            "UTR No.:",
            "HDFCN52026110712345",
            "Date:",
            "07/11/2026",
            "Sent by:",
            "ACME INDIA PVT LTD",
            "Sender Bank IFSC:",
            "HDFC0000001",
        ),
        (
            "sbi_neft_credit",
            "savings",
            "3456",
            Decimal(12500),
            date(2026, 11, 7),
            "ACME INDIA PVT LTD",
            "HDFCN52026110712345",
            "neft",
            None,
        ),
    ),
    (
        email(
            "NEFT Transaction",
            "Thank you for banking with State Bank of India.",
            "The details of the NEFT transaction originated by you are given below.",
            "A/c Debited:",
            "XX3456",
            "Date:",
            "15/10/2026",
            "UTR No.:",
            "SBIN426288123456",
            "Beneficiary Name:",
            "A FRIEND",
            "Beneficiary A/c No.:",
            "XX9876",
            "Bank IFSC:",
            "ICIC0000001",
            "Amount Remitted:",
            "INR 5,000.00",
        ),
        (
            "sbi_neft_debit",
            "savings",
            "3456",
            Decimal(-5000),
            date(2026, 10, 15),
            "A FRIEND",
            "SBIN426288123456",
            "neft",
            None,
        ),
    ),
    (
        YONO_TRANSFER,
        (
            "sbi_yono_transfer",
            "savings",
            "3456",
            Decimal(-5000),
            date(2026, 11, 20),
            "A FRIEND",
            "123456789",
            None,
            None,
        ),
    ),
]


@pytest.mark.parametrize(("mail", "expected"), CASES, ids=[c[1][0] for c in CASES])
def test_each_template(mail: FetchedEmail, expected: tuple[object, ...]) -> None:
    a = bank.read_alert(mail)
    assert a is not None
    got = (
        a.template,
        a.account_kind,
        a.account_suffix,
        a.amount,
        a.on,
        a.counterparty,
        a.reference,
        a.method,
        a.balance,
    )
    assert got == expected


def test_a_transaction_takes_the_alerts_time_else_when_its_email_arrived() -> None:
    upi, card = CASES[0][0], CASES[1][0]  # the UPI alert (19 Nov) states no time; the card alert does
    same_day = datetime(2026, 11, 19, 14, 5, tzinfo=UTC)  # 19:35 on the 19th in India
    late = datetime(2026, 11, 19, 18, 45, tzinfo=UTC)  # 00:15 on the 20th in India

    def at(mail: FetchedEmail, received_at: datetime) -> datetime | None:
        alert = bank.read_alert(replace(mail, received_at=received_at))
        assert alert is not None
        return alert.at

    assert at(upi, same_day) == same_day
    assert at(upi, late) is None  # another day's time would mislead
    assert at(card, same_day) == datetime(2026, 10, 18, 19, 5, 11, tzinfo=IST)  # the alert's own time wins
    neft = next(mail for mail, expected in CASES if expected[0] == "sbi_neft_credit")  # dated 7 Nov
    assert at(neft, datetime(2026, 11, 7, 14, 5, tzinfo=UTC)) is None  # sent hours after the credit


@pytest.fixture
def ctx(session: Session, cipher: Cipher) -> ParseContext:
    return ParseContext(session=session, passwords=[], source_ref="1:m1", cipher=cipher, mailbox_id=1)


def test_store_dedupes_and_records_balance(session: Session, ctx: ParseContext) -> None:
    upi = CASES[0][0]
    deposit = CASES[5][0]
    for mail in (upi, upi, deposit):
        assert bank.parse(mail, ctx) is True
    session.flush()

    rows = session.execute(
        select(CashTransaction.amount, CashTransaction.dedupe_key, CashTransaction.description)
    ).all()
    assert sorted(tuple(r) for r in rows) == sorted(
        [
            (Decimal("-250.50"), "ref:634512987654", "UPI to KABEER STORES"),
            (Decimal(150000), "gmail:1:m1", "TXN from ACME INDIA PRIVATE LIMITED-Salary-10"),
        ]
    )
    assert session.scalar(select(func.count()).select_from(Account)) == 1  # same HDFC ••4321 account
    assert session.scalar(select(BalanceSnapshot.balance)) == Decimal("210500.75")


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (
            "Dear Cardholder, This is to inform you that, Rs.150.00 has been credited to your credit card ending with 2204 as reversal of UPI trxn. dated 26-04-26 at TEST SNACKS (UPI Ref No. 43867400000) - SBI Card .",
            ("sbi_card_reversal", "credit_card", "2204", Decimal(150), date(2026, 4, 26), "TEST SNACKS"),
        ),
        (
            "Dear Customer, Your A/C XXXXX992205 Credited. INR 62,244.00 on 10/04/26 on account of Closure of TD A/c XXXXX992206.-SBI",
            (
                "sbi_account_closure",
                "savings",
                "2205",
                Decimal(62244),
                date(2026, 4, 10),
                "Closure of TD A/c XXXXX992206",
            ),
        ),
    ],
)
def test_sbi_card_reversals_and_deposit_closures(row: str, expected: tuple[object, ...]) -> None:
    a = bank.read_alert(email("Alert", row))
    assert a is not None
    assert (a.template, a.account_kind, a.account_suffix, a.amount, a.on, a.counterparty) == expected


def test_unknown_transaction_layout_fails_for_review_and_others_are_ignored() -> None:
    with pytest.raises(bank.UnknownTemplateError):
        bank.read_alert(email("Alert", "Your card was debited for Rs 99 at SHOP"))
    assert (
        bank.read_alert(email("Your PhonePe SBI Card Monthly Statement", "Total due Rs 500, debited on 5th"))
        is None
    )
    assert (
        bank.read_alert(email("Transaction declined", "Your transaction for Rs INR 999 at X was declined"))
        is None
    )
    assert bank.read_alert(email("Great News! Credit Card application approved", "Welcome aboard")) is None
    failed_payment = (
        "Merchant name: CRED Amount: Rs. 3605.00 Reason: The transaction amount exceeds the limit. debited"
    )
    assert bank.read_alert(email("Payment unsuccessful HDFC Bank Debit Card xx1111", failed_payment)) is None
    failed_transfer = replace(YONO_TRANSFER, html=YONO_TRANSFER.html.replace(">Successful<", ">Failed<"))
    with pytest.raises(bank.UnknownTemplateError):  # not recorded as a debit
        bank.read_alert(failed_transfer)


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (
            "Greetings from SBI, Your A/C XXXXX123456 has a debit by transfer of Rs 1,500.00 on 08/11/26. Avl Bal Rs 50,000.00.",
            ("sbi_account", Decimal(-1500), "transfer", Decimal(50000)),
        ),
        (
            "Greetings from SBI! Your A/C XXXXX123456 Credited INR 2,000.00 on 31/10/26 -Deposit by TEST. Avl Bal INR 52,000.00-SBI",
            ("sbi_account_transfer", Decimal(2000), "Deposit by TEST", Decimal(52000)),
        ),
        (
            "INR 25,000.00 has been debited from your account ending xxxxxxxxxx4321 on 05-11-26 and credited to the account ending xxxxxxxxxx9876 via IMPS. Available Balance: INR 75,000.00",
            ("hdfc_transfer", Decimal(-25000), "the account ending xxxxxxxxxx9876", Decimal(75000)),
        ),
        (
            "Rs.199.00 spent on your SBI Credit Card ending 9988 at CAFE on 12/11/26. Trxn. not done by you?",
            ("sbi_card", Decimal(-199), "CAFE", None),
        ),
        (
            "Rs.60.00 spent on your Add-on SBI Credit Card XX9988 at JUICE on 12-11-26 via UPI (Ref No. 531600000001). Trxn. not done by you?",
            ("sbi_card", Decimal(-60), "JUICE", None),
        ),
        (
            "Your account has been credited for NEFT received as per the details given below Credited to Your A/c XX3456 Amount Rs. 1,250.50 UTR No HDFCN52026110712345 Date 07/11/2026 Sent by ACME LTD Sender Bank IFSC HDFC0000001",
            ("sbi_neft_credit", Decimal("1250.50"), "ACME LTD", None),
        ),
        (
            "Thank you for using YONO SBI for Fund Transfer Transaction Status Successful Amount INR 5000 Transaction Number 123456789 Date of Transaction 20.11.2026 Debit account XXXXXXX3456 Beneficiary Name Beneficiary Account Number x9876",
            ("sbi_yono_transfer", Decimal(-5000), None, None),
        ),
    ],
)
def test_template_variants(row: str, expected: tuple[object, ...]) -> None:
    a = bank.read_alert(email("Alert", row))
    assert a is not None
    assert (a.template, a.amount, a.counterparty, a.balance) == expected


def test_balance_only_alert_records_a_snapshot(session: Session, ctx: ParseContext) -> None:
    mail = email(
        "View: Account update for your HDFC Bank A/c",
        "The available balance in your account ending XX4321 is Rs. INR 1,23,456.78 as of 30-OCT-26.",
    )
    assert bank.read_alert(mail) is None
    assert bank.parse(mail, ctx) is True
    snap = session.scalars(select(BalanceSnapshot)).one()
    assert snap.balance == Decimal("123456.78")
    assert snap.as_of.astimezone(IST).date() == date(2026, 10, 30)


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        (
            (
                "We're writing to let you know that Rs.1500.00 has been successfully credited to your HDFC Bank account ending in 4321.",
                "Transaction Details:",
                "a. Date: 05-11-26",
                "b. Sender: TEST PERSON (VPA: test@okaxis)",
                "c. UPI Reference Number: 123456789012",
            ),
            ("hdfc_upi_credit", Decimal(1500), date(2026, 11, 5), "TEST PERSON", "123456789012", "upi"),
        ),
        (
            (
                "This is to inform you that Rs. 25,000.00 has been debited from your Account number XX4321 for Credit Card Payment done using HDFC Bank Online Banking.",
            ),
            (
                "hdfc_netbanking_debit",
                Decimal(-25000),
                date(2026, 11, 20),
                "Credit Card Payment done using HDFC Bank Online Banking",
                None,
                "netbanking",
            ),
        ),
        (
            (
                "Your account XX4321 is credited with INR 3,000.00 on 30/10/26 at 18:20:01 at Sometown via Cash Deposit Machine.",
                "Your available balance is INR 13,000.00",
            ),
            (
                "hdfc_account_credit",
                Decimal(3000),
                date(2026, 10, 30),
                "Sometown via Cash Deposit Machine",
                None,
                "cash",
            ),
        ),
        (
            (
                "Thank you for using your HDFC Bank Debit Card ending 1111 for ATM withdrawal for Rs 2000.00 in CHENNAI at TEST BRANCH on 01-11-2026 10:00:00.",
                "After the above transaction, the total available balance on your card is Rs 11000.00.",
            ),
            ("hdfc_debit_card_atm", Decimal(-2000), date(2026, 11, 1), "CHENNAI at TEST BRANCH", None, "atm"),
        ),
    ],
)
def test_more_hdfc_layouts(rows: tuple[str, ...], expected: tuple[object, ...]) -> None:
    a = bank.read_alert(email("View: Account update for your HDFC Bank A/c", *rows))
    assert a is not None
    assert (a.template, a.amount, a.on, a.counterparty, a.reference, a.method) == expected


def test_debit_card_alert_uses_the_only_savings_account(session: Session, ctx: ParseContext) -> None:
    bank.parse(CASES[0][0], ctx)  # creates HDFC savings ••4321
    atm = email(
        "Alert",
        "Thank you for using your HDFC Bank Debit Card ending 1111 for ATM withdrawal for Rs 2000.00 in CHENNAI at X on 01-11-2026 10:00:00.",
        gmail_id="atm",
    )
    bank.parse(atm, ParseContext(session, [], "1:atm", ctx.cipher, 1))
    session.flush()
    assert session.scalar(select(func.count()).select_from(Account)) == 1


def test_debit_card_alert_uses_the_linked_account_when_the_bank_has_several(
    session: Session, ctx: ParseContext
) -> None:
    bank.parse(CASES[0][0], ctx)  # HDFC savings ••4321
    other = Account(
        kind="savings",
        name="Family",
        identifier="2202",
        details={},
        institution_id=session.scalars(select(Account.institution_id)).one(),
    )
    session.add(other)
    session.flush()
    linked = session.scalars(select(Account).where(Account.identifier == "4321")).one()
    linked.details = {"debit_cards": ["1111"]}
    session.flush()

    atm = email(
        "Alert",
        "Thank you for using your HDFC Bank Debit Card ending 1111 for ATM withdrawal for Rs 2000.00 in CHENNAI at X on 01-11-2026 10:00:00.",
        gmail_id="atm",
    )
    bank.parse(atm, ParseContext(session, [], "1:atm", ctx.cipher, 1))
    session.flush()
    assert (
        session.scalars(select(CashTransaction.account_id).where(CashTransaction.amount == -2000)).one()
        == linked.id
    )


def test_debit_card_alert_uses_the_savings_account_of_the_same_mailbox(
    session: Session, ctx: ParseContext
) -> None:
    owner = Person(name="Spouse", relation="spouse")
    session.add(owner)
    session.flush()
    session.add_all(
        [
            GmailAccount(id=1, email="me@example.com", refresh_token_enc=b"x"),
            GmailAccount(id=2, email="spouse@example.com", refresh_token_enc=b"x", owner_id=owner.id),
        ]
    )
    session.flush()
    bank.parse(CASES[0][0], ctx)  # HDFC ••4321, from mailbox 1
    spouse_alert = email(
        "Alert",
        "Rs.10.00 is debited from your account ending 2202 towards VPA x@ybl (SHOP) on 19-11-26.",
        "UPI transaction reference no.: 634512987000.",
        gmail_id="s1",
    )
    bank.parse(spouse_alert, ParseContext(session, [], "2:s1", ctx.cipher, 2))
    atm = email(
        "Alert",
        "Thank you for using your HDFC Bank Debit Card ending 2210 for ATM withdrawal for Rs 2000.00 in CHENNAI at X on 01-11-2026 10:00:00.",
        gmail_id="atm",
    )
    bank.parse(atm, ParseContext(session, [], "2:atm", ctx.cipher, 2))
    session.flush()

    spouse = session.scalars(select(Account).where(Account.identifier == "2202")).one()
    assert spouse.owner_id == owner.id  # the mailbox's owner
    assert spouse.details == {"debit_cards": ["2210"]}
    assert session.scalars(
        select(CashTransaction.account_id).where(CashTransaction.amount == -2000)
    ).one() == (spouse.id)
    assert session.scalar(select(func.count()).select_from(Account)) == 2  # no ••card-2210 account


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (
            "Rs.250.00 has been debited from account 4321 to VPA shop@okaxis TEST SHOP on 05-01-25. Your UPI transaction reference number is 412345678901.",
            ("hdfc_upi_old", "savings", Decimal(-250), "TEST SHOP", "shop@okaxis", "412345678901"),
        ),
        (
            "Rs. 1500.00 is successfully credited to your account **4321 by VPA friend@okicici A FRIEND on 06-01-25. Your UPI transaction reference number is 412345678902.",
            ("hdfc_upi_old", "savings", Decimal(1500), "A FRIEND", "friend@okicici", "412345678902"),
        ),
        (
            "Rs.80.00 has been debited from your HDFC Bank RuPay Credit Card XX5555 to q123@ybl TEA SHOP on 07-01-25. Your UPI transaction reference number is 412345678903.",
            ("hdfc_rupay_upi", "credit_card", Decimal(-80), "TEA SHOP", "q123@ybl", "412345678903"),
        ),
        (
            "Rs.499.00 is debited from your HDFC Bank Credit Card ending 7788 towards NETFLIX on 08 Jan, 2025 at 10:00:00.",
            ("hdfc_card", "credit_card", Decimal(-499), "NETFLIX", None, None),
        ),
        (
            "Your A/c xxxxxxxxxx4321 is debited for INR 35,000.00 on 03-01-25 and A/c xxxxxxxx2205 is credited. (IMPS Ref No. 500312345678). Available balance is INR 1,00,000.00.",
            ("hdfc_imps_old", "savings", Decimal(-35000), "A/c xxxxxxxx2205", None, "500312345678"),
        ),
        (
            "Rs.450.00 is debited from your HDFC Bank Debit Card ending 1111 at TEST STORE on 09 Jan, 2025 at 11:00:00.",
            ("hdfc_debit_card", "savings", Decimal(-450), "TEST STORE", None, None),
        ),
        (
            "Thank you for using your HDFC Bank Debit Card ending 1111 for Rs 9000.00 at BILLDESK HDFC CC PAYMENT on 10-01-2025 12:00:00. After the transaction, the available balance on your card is Rs 50000.00.",
            ("hdfc_debit_card_old", "savings", Decimal(-9000), "BILLDESK HDFC CC PAYMENT", None, None),
        ),
        (
            "The amount credited/deposited is INR 1,00,000.00 in your account XX4321 on 11-JAN-2025 on account of NEFT-ACME-SALARY Your A/c is at HDFC Bank as on date Your Available balance is INR 2,00,000.00",
            ("hdfc_amount_alert_old", "savings", Decimal(100000), "NEFT-ACME-SALARY", None, None),
        ),
        (
            "The amount withdrawn is INR 5,000.00 in your account XX4321 on 12-JAN-2025 on account of ATM-WDL Your A/c is at HDFC Bank as on date Your Available balance is INR 95,000.00",
            ("hdfc_amount_alert_old", "savings", Decimal(-5000), "ATM-WDL", None, None),
        ),
        (
            "Rs.INR 20,000.00 has been successfully credited to your account ending XX4321 by NEFT ACME-REF on 13-JAN-2025. Your A/c is at HDFC Bank. Your available balance is Rs. INR 1,20,000.00",
            ("hdfc_neft_credit_old", "savings", Decimal(20000), "NEFT ACME-REF", None, None),
        ),
        (
            "Rs.INR 2,90,000.00 has been successfully added to your account ending XX4321 from NEFT ACME-SAL on 30-OCT-2025. The available balance in your account is Rs. INR 3,10,000.00",
            ("hdfc_neft_credit_old", "savings", Decimal(290000), "NEFT ACME-SAL", None, None),
        ),
        (
            "Cheque of INR 1,500.00 has been successfully deposited in your A/c ending XX4321 from ACME LTD on 02-MAR-2026. The available balance in your account is INR 50,000.00 and this may not include uncleared amount.",
            ("hdfc_neft_credit_old", "savings", Decimal(1500), "ACME LTD", None, None),
        ),
        (
            "Rs.60.00 is debited from your HDFC Bank RuPay Credit Card ending 5555 and credited to VPA tea@okaxis (TEA SHOP) on 14 Jan, 2025. UPI transaction reference no.: 412345678904",
            ("hdfc_rupay_upi_v2", "credit_card", Decimal(-60), "TEA SHOP", "tea@okaxis", "412345678904"),
        ),
        (
            "Transaction Details: Rs.99.50 has been debited from your RuPay Credit Card (ending 5555) Paid to ***SHOP@axl Date: 30-11-26 UPI Transaction Reference Number: 612345678901 Important Note: If you made this transaction, no action is needed.",
            ("hdfc_rupay_upi_v3", "credit_card", Decimal("-99.50"), None, "***SHOP@axl", "612345678901"),
        ),
        (
            "Dear Customer, Rs.10000.00 has been debited from account **4321 to account **2208 on 14-04-25.Your UPI transaction reference number is 112345678901.",
            ("hdfc_upi_to_account_old", "savings", Decimal(-10000), "account **2208", None, "112345678901"),
        ),
        (
            "Rs.INR 15,000.00 is debited from your account ending XX4321 and credited to IMPS-524400000000-A FRIEND-HDFC-xxxxxxxxxx2202-RD on 01-SEP-2025 Your A/c is at HDFC Bank TEST BRANCH Your available balance is Rs. INR 1,99,213.29",
            (
                "hdfc_debit_to_old",
                "savings",
                Decimal(-15000),
                "IMPS-524400000000-A FRIEND-HDFC-xxxxxxxxxx2202-RD",
                None,
                None,
            ),
        ),
        (
            "The amount debited/drawn is INR 25,000.00 from your account XX4321 on 03-AUG-2025 on account of IMPS-521500000000-A FRIEND-HDFC-xxxxxxxxxx2202-Savings Your A/c is at HDFC Bank TEST BRANCH Your available balance is INR 1,23,214.26",
            (
                "hdfc_amount_alert_old",
                "savings",
                Decimal(-25000),
                "IMPS-521500000000-A FRIEND-HDFC-xxxxxxxxxx2202-Savings",
                None,
                None,
            ),
        ),
        (
            "Thank you for using HDFC Bank Debit Card ending with 1111 for Rs. 500.00 at WWW AMAZON IN on 09-07-2025 07:33:21. For more details on this transaction, please visit Netbanking.",
            ("hdfc_debit_card_old", "savings", Decimal(-500), "WWW AMAZON IN", None, None),
        ),
    ],
)
def test_older_hdfc_layouts(row: str, expected: tuple[object, ...]) -> None:
    a = bank.read_alert(email("Alert", row))
    assert a is not None
    assert (a.template, a.account_kind, a.amount, a.counterparty, a.vpa, a.reference) == expected


def _dated(mail: FetchedEmail, gmail_id: str, received_at: datetime) -> FetchedEmail:
    return replace(mail, gmail_id=gmail_id, received_at=received_at)


def test_a_reused_reference_does_not_drop_the_next_alert(session: Session, ctx: ParseContext) -> None:
    emi = "Rs.15388.00 has been debited from HDFC Bank Account Number XXXXXXXXXX4321 towards UNION BANK OF INDIA/1234567890 with UMRN HDFC0000000000000001 on {}."
    emails = [email("Account update", emi.format(day)) for day in ("13-Oct-2026", "13-Nov-2026")]
    reversal = "Rs.150.00 has been credited to your credit card ending with 2204 as reversal of UPI trxn. dated 26-04-26 at TEST SNACKS (UPI Ref No. 43867400000)"
    debit = "Rs.150.00 spent on your SBI Credit Card ending 2204 at TEST SNACKS on 26-04-26 via UPI (Ref No. 43867400000)"
    emails += [email("Alert", debit), email("Alert", reversal)]
    for mail in [*emails, *emails]:  # a second read of the same emails adds nothing
        assert bank.parse(mail, ctx) is True
    session.flush()

    rows = session.execute(
        select(CashTransaction.occurred_on, CashTransaction.amount).order_by(
            CashTransaction.occurred_on, CashTransaction.amount
        )
    ).all()
    assert [tuple(r) for r in rows] == [
        (date(2026, 4, 26), Decimal(-150)),
        (date(2026, 4, 26), Decimal(150)),
        (date(2026, 10, 13), Decimal(-15388)),
        (date(2026, 11, 13), Decimal(-15388)),
    ]


def test_an_alert_sent_to_two_mailboxes_is_stored_once(session: Session, cipher: Cipher) -> None:
    session.add_all(
        [
            GmailAccount(id=1, email="me@example.com", refresh_token_enc=b"x"),
            GmailAccount(id=2, email="spouse@example.com", refresh_token_enc=b"x"),
            EmailSource(name="bank_alerts", senders=[], parser="bank_alert"),
        ]
    )
    session.flush()
    spend = "Rs.207.00 spent on your SBI Credit Card ending 2100 at SHOP on 20-11-26."
    base = email("Transaction Alert", spend)
    received = base.received_at

    def deliver(mailbox: int, gmail_id: str, at: datetime) -> None:
        mail = _dated(base, gmail_id, at)
        session.add(
            ProcessedEmail(
                account_id=mailbox, gmail_id=gmail_id, source="bank_alerts", received_at=at, status="parsed"
            )
        )
        bank.parse(mail, ParseContext(session, [], f"{mailbox}:{gmail_id}", cipher, mailbox))
        session.flush()

    deliver(1, "a1", received)
    deliver(2, "b1", received + timedelta(seconds=3))  # the same alert for the other cardholder
    deliver(1, "a2", received + timedelta(hours=2))  # the same purchase again later is a new one
    assert session.scalars(select(CashTransaction.source_ref).order_by(CashTransaction.id)).all() == [
        "1:a1",
        "1:a2",
    ]

    first = session.scalars(select(CashTransaction)).first()
    assert first is not None
    first.deleted_at = received
    session.flush()
    deliver(2, "b2", received + timedelta(seconds=1))  # a deleted transaction does not come back
    assert session.scalar(select(func.count()).select_from(CashTransaction)) == 2


def test_an_sbi_transfer_announced_in_two_emails_is_stored_once(session: Session, ctx: ParseContext) -> None:
    alert = email(
        "CBSSBI ALERT",
        "Your A/C XXXXX123456 Debited INR 5,000.00 on 20/11/26 -Transferred to Ms. A FRIEND. Avl Balance INR 97,000.00-SBI",
    )
    first = YONO_TRANSFER.received_at

    def read(mail: FetchedEmail, gmail_id: str, at: datetime) -> None:
        assert bank.parse(_dated(mail, gmail_id, at), replace(ctx, source_ref=f"1:{gmail_id}")) is True
        session.flush()

    read(YONO_TRANSFER, "yono1", first)
    read(alert, "alert1", first + timedelta(seconds=40))  # the account alert about the same transfer
    later = first + timedelta(
        hours=3
    )  # the same amount again is another transfer; this time the alert is read first
    read(alert, "alert2", later + timedelta(seconds=40))
    read(YONO_TRANSFER, "yono2", later)
    read(alert, "alert3", later + timedelta(minutes=2))  # and once more within minutes: stored, like alert2

    assert session.scalars(select(CashTransaction.source_ref).order_by(CashTransaction.id)).all() == [
        "1:yono1",
        "1:alert2",
        "1:alert3",
    ]
    assert session.scalar(select(func.count()).select_from(Account)) == 1
    assert (
        session.scalar(select(func.count()).select_from(BalanceSnapshot)) == 3
    )  # every alert's balance is kept
