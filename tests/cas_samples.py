"""Made-up CAS statements for tests. No real statement or personal detail appears here."""

from datetime import date
from decimal import Decimal

from casparser.enums import CASFileType, FileType, TransactionType
from casparser.types import (
    CASData,
    Folio,
    InvestorInfo,
    Scheme,
    SchemeValuation,
    StatementPeriod,
    TransactionData,
)

D = Decimal
KEY = b"k" * 32
T = TransactionType
FOLIO = "9990001/23"
INVESTOR = InvestorInfo(
    name="Test Person", email="test.person@example.test", address="1 Test Road", mobile="9000000000"
)


def tx(
    day: int,
    kind: TransactionType,
    amount: str | None,
    units: str | None,
    nav: str | None,
    balance: str | None,
) -> TransactionData:
    return TransactionData(
        date=date(2024, 1, day),
        description="made-up description",
        amount=None if amount is None else D(amount),
        units=None if units is None else D(units),
        nav=None if nav is None else D(nav),
        balance=None if balance is None else D(balance),
        type=kind,
    )


def good_transactions() -> list[TransactionData]:
    # Worked by hand: 5,000 at NAV 50.0000 buys 100 units, less 0.005% stamp duty (0.25) taken
    # as 0.005 units: the statement shows 99.995. Selling 50 units at NAV 60 returns 3,000.
    # 99.995 - 50.000 = 49.995.
    return [
        tx(2, T.PURCHASE_SIP, "5000.00", "99.995", "50.0000", "99.995"),
        tx(2, T.STAMP_DUTY_TAX, "0.25", None, None, None),
        tx(20, T.REDEMPTION, "3000.00", "-50.000", "60.0000", "49.995"),
    ]


def transactions_after_opening_10() -> list[TransactionData]:
    """The same trades on a scheme that already held 10 units: balances start from 10."""
    return [
        tx(2, T.PURCHASE_SIP, "5000.00", "99.995", "50.0000", "109.995"),
        tx(20, T.REDEMPTION, "3000.00", "-50.000", "60.0000", "59.995"),
    ]


def statement(
    transactions: list[TransactionData] | None = None,
    *,
    open_units: str = "0",
    close_units: str = "49.995",
    cas_type: CASFileType = CASFileType.DETAILED,
    file_type: FileType = FileType.CAMS,
    warnings: list[str] | None = None,
) -> CASData:
    scheme = Scheme(
        scheme="Example Growth Fund - Direct Plan - Growth",
        advisor="ARN-0000",
        rta_code="EX1",
        rta="CAMS",
        isin="INF000A00000",
        amfi="100001",
        nominees=["Made Up"],
        open=D(open_units),
        close=D(close_units),
        close_calculated=D(close_units),
        valuation=SchemeValuation(date=date(2024, 1, 31), nav=D("60.0000"), value=D("2999.70")),
        transactions=good_transactions() if transactions is None else transactions,
    )
    return CASData(
        statement_period=StatementPeriod(**{"from": "01-Jan-2024", "to": "31-Jan-2024"}),
        folios=[
            Folio(
                folio=FOLIO,
                amc="Example AMC",
                name="Test Person",
                PAN="AAAAA0000A",
                schemes=[scheme],
            )
        ],
        investor_info=INVESTOR,
        cas_type=cas_type,
        file_type=file_type,
        parse_warnings=warnings or [],
    )
