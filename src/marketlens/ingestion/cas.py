"""Read a CAMS/KFintech detailed CAS (Consolidated Account Statement) into plain data.

    uv run python -m marketlens.ingestion.cas_load data/cas/statement.pdf

This module turns what the `casparser` library returns into our own records, with no personal
details, and refuses the whole statement if anything does not add up. Loading into Postgres is in
`marketlens.ingestion.cas_load`, which also has the command above. The rules are in DECISIONS 018.

What is kept: scheme, ISIN, dates, transaction types, amounts, units, NAVs, and a keyed hash plus
the last four characters of each folio number. What is dropped: the investor's name, email,
address and phone, PAN, KYC status, nominees, advisor codes and transaction descriptions.
"""

import hmac
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from casparser.enums import CASFileType, FileType, TransactionType
from casparser.types import CASData, Folio, Scheme

T = TransactionType

# Units are positive when bought and negative when sold, as the statement prints them.
UNITS_IN = frozenset(
    {T.PURCHASE, T.PURCHASE_SIP, T.SWITCH_IN, T.SWITCH_IN_MERGER, T.DIVIDEND_REINVEST}
)
UNITS_OUT = frozenset({T.REDEMPTION, T.SWITCH_OUT, T.SWITCH_OUT_MERGER})
NO_UNITS = frozenset({T.DIVIDEND_PAYOUT, T.STT_TAX, T.STAMP_DUTY_TAX, T.TDS_TAX})
# Anything else (gifts, transmission, bonus, segregation, reversal, MISC, UNKNOWN) is refused until
# we have worked out what it means for a return.
HANDLED = UNITS_IN | UNITS_OUT | NO_UNITS

# Column sizes in raw.cas_*: a value with more decimal places would be rounded, so it is refused.
AMOUNT_PLACES, UNITS_PLACES, NAV_PLACES = 2, 4, 6

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class CasRejectedError(Exception):
    """The statement was refused. `reasons` lists every problem found, not just the first."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


@dataclass(frozen=True)
class CasTransaction:
    row: int  # position within the scheme, from 1
    tx_date: date
    tx_type: str
    amount: Decimal
    units: Decimal | None
    nav: Decimal | None
    nav_derived: bool  # True: the statement printed no NAV and this is amount / units
    balance: Decimal | None  # running unit balance printed after this row


@dataclass(frozen=True)
class CasScheme:
    folio_hash: str
    folio_last4: str
    isin: str | None
    amfi_code: str | None  # as the library found it; we map by ISIN ourselves in dbt
    scheme_name: str
    open_units: Decimal
    close_units: Decimal
    valuation_date: date
    valuation_nav: Decimal
    valuation_value: Decimal
    transactions: list[CasTransaction]


@dataclass(frozen=True)
class CasStatement:
    source: str  # CAMS or KFINTECH
    period_from: date
    period_to: date
    schemes: list[CasScheme]

    @property
    def transaction_count(self) -> int:
        return sum(len(scheme.transactions) for scheme in self.schemes)


def folio_digest(folio: str, key: bytes) -> tuple[str, str]:
    """(keyed hash, last four letters/digits) of a folio number."""
    cleaned = "".join(character for character in folio if character.isalnum()).upper()
    return hmac.new(key, cleaned.encode(), "sha256").hexdigest(), cleaned[-4:]


def statement_from_cas(data: CASData, folio_key: bytes) -> CasStatement:
    """Convert and check a parsed statement. Raises CasRejectedError listing every problem."""
    problems: list[str] = []
    # The library may hand back enum members or their plain-string values; the constructor
    # accepts both.
    file_type, cas_type = FileType(data.file_type), CASFileType(data.cas_type)
    if file_type not in (FileType.CAMS, FileType.KFINTECH):
        problems.append(f"{file_type.value} statements are not supported (CAMS/KFintech only)")
    if cas_type is not CASFileType.DETAILED:
        problems.append(f"a {cas_type.value} statement has no transactions; use a DETAILED one")
    problems += [f"the parser warned: {warning}" for warning in data.parse_warnings]
    period_from = _period_date(data.statement_period.from_)
    period_to = _period_date(data.statement_period.to)
    if period_from is None or period_to is None:
        problems.append("the statement period could not be read")

    schemes: list[CasScheme] = []
    for folio in data.folios:
        for scheme in folio.schemes:
            converted, scheme_problems = _convert_scheme(folio, scheme, folio_key)
            problems += scheme_problems
            if converted is not None:
                schemes.append(converted)
    if not schemes and not problems:
        problems.append("the statement holds no schemes")
    if problems or period_from is None or period_to is None:
        raise CasRejectedError(problems)
    return CasStatement(file_type.value, period_from, period_to, schemes)


def _convert_scheme(
    folio: Folio, scheme: Scheme, folio_key: bytes
) -> tuple[CasScheme | None, list[str]]:
    folio_hash, last4 = folio_digest(folio.folio, folio_key)
    label = f"{scheme.scheme} (folio ending {last4})"
    problems: list[str] = []

    if scheme.open != 0:
        problems.append(
            f"{label}: opens with {scheme.open} units, so older history is missing and returns "
            "would be wrong. Download a statement that starts before your first investment"
        )
    transactions: list[CasTransaction] = []
    running = scheme.open
    for row, tx in enumerate(scheme.transactions, start=1):
        where = f"{label}, row {row}"
        kind = TransactionType(tx.type)
        if kind not in HANDLED:
            problems.append(f"{where}: transaction type {kind.value} is not handled yet")
            continue
        if not isinstance(tx.date, date):
            problems.append(f"{where}: the date {tx.date!r} could not be read")
            continue
        if tx.amount is None:
            problems.append(f"{where}: no amount")
            continue
        if tx.units is not None:
            if kind in UNITS_IN and tx.units <= 0:
                problems.append(f"{where}: {kind.value} with {tx.units} units (should be positive)")
            if kind in UNITS_OUT and tx.units >= 0:
                problems.append(f"{where}: {kind.value} with {tx.units} units (should be negative)")
            running += tx.units
        elif kind in UNITS_IN | UNITS_OUT:
            problems.append(f"{where}: {kind.value} without units")
            continue
        for name, value, places in (
            ("amount", tx.amount, AMOUNT_PLACES),
            ("units", tx.units, UNITS_PLACES),
            ("NAV", tx.nav, NAV_PLACES),
            ("balance", tx.balance, UNITS_PLACES),
        ):
            if value is not None and not _fits(value, places):
                problems.append(f"{where}: {name} {value} has more than {places} decimal places")
        if tx.balance is not None and tx.balance != running:
            problems.append(
                f"{where}: the statement's running balance is {tx.balance}, our sum is {running}"
            )
        transactions.append(
            CasTransaction(
                row, tx.date, kind.value, tx.amount, tx.units, tx.nav, tx.nav_derived, tx.balance
            )
        )
    if running != scheme.close:
        problems.append(
            f"{label}: units do not reconcile: {scheme.open} + transactions = {running}, "
            f"but the statement closes at {scheme.close}"
        )
    if not isinstance(scheme.valuation.date, date):
        problems.append(f"{label}: the valuation date {scheme.valuation.date!r} could not be read")
    if problems or not isinstance(scheme.valuation.date, date):
        return None, problems
    return (
        CasScheme(
            folio_hash=folio_hash,
            folio_last4=last4,
            isin=scheme.isin or None,
            amfi_code=scheme.amfi or None,
            scheme_name=scheme.scheme,
            open_units=scheme.open,
            close_units=scheme.close,
            valuation_date=scheme.valuation.date,
            valuation_nav=scheme.valuation.nav,
            valuation_value=scheme.valuation.value,
            transactions=transactions,
        ),
        problems,
    )


def _fits(value: Decimal, places: int) -> bool:
    try:
        return value.is_finite() and value == value.quantize(Decimal(1).scaleb(-places))
    except InvalidOperation:
        return False


def _period_date(text: str) -> date | None:
    """'01-Apr-2024' -> date. Month names are matched here, not by strptime, which follows the
    computer's language settings."""
    match = re.fullmatch(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})", text.strip())
    if match is None or match[2].title() not in MONTHS:
        return None
    try:
        return date(int(match[3]), MONTHS.index(match[2].title()) + 1, int(match[1]))
    except ValueError:
        return None
