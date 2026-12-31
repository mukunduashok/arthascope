"""Amazon Pay email tests: layouts copied from real mails (names and values made up)."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import Cipher
from app.db.models import Account, BalanceSnapshot, CashTransaction
from app.ingest.message import FetchedEmail
from app.parsers import ParseContext, amazon_pay, bank


def mail(subject: str, text: str, gmail_id: str = "m1") -> FetchedEmail:
    return FetchedEmail(
        gmail_id, datetime(2026, 12, 13, 4, 18, tzinfo=UTC), "no-reply@amazonpay.in", subject, text, ""
    )


VOUCHER_PAYMENT = mail(
    "₹121.00 was paid on Amazon.in",
    "Hi Asha, Thanks for using Amazon Vouchers. Your payment was successful . "
    "Paid on Amount Amazon.in ₹121.00 "
    "Paid using Amazon Shopping Voucher ₹121.00 Order ID 408-0353162-3277955 Order Date 13 Dec 2026 "
    "To report any unauthorised transaction, please click here",
)
BALANCE_PAYMENT = mail(
    "Rs 224.00 was paid on Amazon.in",
    "Hi Asha, Thank you for using Amazon Pay Balance. Your payment was successful . Paid on Amount Amazon.in "
    "₹224.00 To report any unauthorised transaction, please click here Order ID 408-4106281-0369937... "
    "Order Date 19 November 2026 Updated Amazon Pay Balance ₹3,117.56 Wallet ₹0.00 Gift Cards ₹81.01",
)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            VOUCHER_PAYMENT,
            (Decimal(-121), date(2026, 12, 13), "Amazon.in", "408-0353162-3277955", None),
        ),
        (
            BALANCE_PAYMENT,
            (Decimal(-224), date(2026, 11, 19), "Amazon.in", "408-4106281-0369937", Decimal("3117.56")),
        ),
        (
            mail(
                "₹33.19 added to your Amazon Pay Wallet.",
                "Hi Asha, You have added ₹33.19 successfully to your Amazon Pay Wallet "
                "To report any unauthorised "
                "transaction, please click here Order ID 408-9025682-2122759 Order Date 14 September 2026 "
                "Updated Amazon Pay Balance ₹127.00 Wallet ₹127.00",
            ),
            (Decimal("33.19"), date(2026, 9, 14), None, "408-9025682-2122759", Decimal(127)),
        ),
        (
            mail(
                "Amazon has added a Refund Voucher to Your Account",
                "Hi Asha, Refund of Rs 1349.04 has been credited back to your Shopping Voucher as requested. "
                "Received Amount Amazon Shopping Voucher ₹1349.04 Reference ID 6014879740730382 "
                "Order Number 407-2642807-5873158 Expiry date 04 Dec 2027",
            ),
            (Decimal("1349.04"), date(2026, 12, 13), None, "6014879740730382", None),
        ),
        (
            mail(
                "Your cashback of ₹17.73 is here!",
                "Hi Asha, Yay! Here's ₹17.73 cashback! "
                "Received Amount Amazon Pay eGift Card ₹17.73 "
                "Updated Amazon Pay Balance ₹10343.25 Wallet ₹0.00 Gift Card ID 6014901204589329",
            ),
            (Decimal("17.73"), date(2026, 12, 13), None, "6014901204589329", Decimal("10343.25")),
        ),
        (
            mail(
                "₹35 added as cashback in Amazon Pay balance for Swiggy Order",
                "Hi Asha, Your cashback of ₹35 for 'Swiggy Order' is here! Cashback added to Amount "
                "Amazon Pay balance ₹35 OrderId P04-5961597-8020614 Gift Card ID 6014859824508452",
            ),
            (Decimal(35), date(2026, 12, 13), None, "6014859824508452", None),
        ),
    ],
)
def test_each_layout(message: FetchedEmail, expected: tuple[object, ...]) -> None:
    e = amazon_pay.read_entry(message)
    assert e is not None
    assert (e.amount, e.on, e.counterparty, e.reference, e.balance) == expected


MERCHANT_PAYMENT = mail(
    "Your payment of ₹ 501.0 to SWIGGY was successful",
    "Hi Asha, Your payment to SWIGGY was Approved Paid to Amount SWIGGY ₹501.0 Seller SWIGGY SWIGGY "
    "Id swiggy-270401673000437 Transaction ID P04-1098010-5770147 "
    "Payment date Friday, 21 August, 2026 21:04:33 PM IST View all transactions",
)
MERCHANT_REFUND = mail(
    "Your refund of ₹21.48 for KPN FARM FRESH PVT LTD is successfully initiated",
    "Hi Asha, Your refund of ₹21.48 for KPN FARM FRESH PVT LTD is successfully initiated "
    "Transaction ID P04-9593631-7442529 Transaction Amount ₹ 431.0 KPN FARM FRESH PVT LTD initiated "
    "refund amount ₹ 22.0 Amazon Pay Cashback (-) ₹ 0.52 Eligible Refund Amount ₹ 21.48 "
    "Refund Date Monday, 11 May, 2026 13:31:41 PM IST Updated Amazon Pay balance ₹ 6745.68 View Statement",
)


def test_merchant_payments_and_refunds_are_read_even_if_the_bank_reports_them_too() -> None:
    paid = amazon_pay.read_entry(MERCHANT_PAYMENT)
    refund = amazon_pay.read_entry(MERCHANT_REFUND)
    assert paid is not None
    assert (paid.amount, paid.on, paid.counterparty, paid.reference, paid.balance) == (
        Decimal("-501.0"),
        date(2026, 8, 21),
        "SWIGGY",
        "P04-1098010-5770147",
        None,
    )
    assert refund is not None
    assert (refund.amount, refund.on, refund.counterparty, refund.balance) == (
        Decimal("21.48"),
        date(2026, 5, 11),
        "KPN FARM FRESH PVT LTD",
        Decimal("6745.68"),
    )


def test_declined_payments_and_notices_are_not_read() -> None:
    declined = mail(
        "Your payment to Zomato Limited was declined",
        "Hi Asha, Your payment to Zomato Limited was Declined In case money has been debited from your "
        "account "
        "it will be refunded in 5-7 days. Seller Zomato Limited Transaction ID P04-2030630-3170988",
    )
    wallet_notice = mail("Your Amazon Pay Wallet account will be marked Inactive", "You have not used it")
    bill = mail(
        "Your Electricity bill payment for Rs. 1134.00 is pending",
        "Hi Asha, Your bill payment of Electricity is pending . Paid to Amount TNEB ₹ 1134.00 Order Id 408-1",
    )
    assert amazon_pay.read_entry(bill) is None
    assert amazon_pay.read_entry(declined) is None
    assert amazon_pay.read_entry(wallet_notice) is None


def test_an_unknown_layout_with_an_amount_is_left_for_review() -> None:
    odd = mail("Paid", "Your payment was successful . Paid on Amount Shop ₹10.00 using UPI")
    with pytest.raises(bank.UnknownTemplateError):
        amazon_pay.read_entry(odd)


def test_parse_stores_once_on_a_wallet_account_with_its_balance(session: Session, cipher: Cipher) -> None:
    ctx = ParseContext(session=session, passwords=[], source_ref="1:m1", cipher=cipher, mailbox_id=1)
    for message in (BALANCE_PAYMENT, BALANCE_PAYMENT, VOUCHER_PAYMENT):
        assert amazon_pay.parse(message, ctx) is True
    session.flush()

    rows = session.execute(
        select(CashTransaction.amount, CashTransaction.dedupe_key, CashTransaction.payment_method).order_by(
            CashTransaction.amount
        )
    ).all()
    assert [tuple(r) for r in rows] == [
        (Decimal(-224), "amazonpay:paid:408-4106281-0369937:224.00", "wallet"),
        (Decimal(-121), "amazonpay:paid:408-0353162-3277955:121.00", "wallet"),
    ]
    account = session.scalars(select(Account)).one()
    assert (account.kind, account.name) == ("wallet", "Amazon Pay Balance")
    assert session.scalar(select(BalanceSnapshot.balance)) == Decimal("3117.56")
    # The email's arrival is the time of the payment made that day (13 Dec), not of the one from 19 Nov.
    times = session.scalars(select(CashTransaction.occurred_at).order_by(CashTransaction.amount)).all()
    assert times == [None, VOUCHER_PAYMENT.received_at]
