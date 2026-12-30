"""CAS checks, on made-up statements. No real statement or personal detail appears here."""

from datetime import date
from decimal import Decimal

import pytest
from casparser.enums import CASFileType, FileType, TransactionType
from casparser.types import CASData

from cas_samples import (
    FOLIO,
    KEY,
    T,
    good_transactions,
    statement,
    transactions_after_opening_10,
    tx,
)
from marketlens.ingestion.cas import CasRejectedError, folio_digest, statement_from_cas

D = Decimal


def reasons(data: CASData) -> list[str]:
    with pytest.raises(CasRejectedError) as refused:
        statement_from_cas(data, KEY)
    return refused.value.reasons


# ------------------------------------------------------------ accepted


def test_a_consistent_statement_is_converted() -> None:
    result = statement_from_cas(statement(), KEY)

    assert (result.source, result.period_from, result.period_to) == (
        "CAMS",
        date(2024, 1, 1),
        date(2024, 1, 31),
    )
    [scheme] = result.schemes
    assert (scheme.open_units, scheme.close_units) == (D("0"), D("49.995"))
    assert (scheme.isin, scheme.amfi_code, scheme.valuation_date) == (
        "INF000A00000",
        "100001",
        date(2024, 1, 31),
    )
    assert [t.tx_type for t in scheme.transactions] == [
        "PURCHASE_SIP",
        "STAMP_DUTY_TAX",
        "REDEMPTION",
    ]
    assert result.transaction_count == 3


def test_no_personal_detail_survives() -> None:
    kept = repr(statement_from_cas(statement(), KEY))
    for personal in ("Test Person", "example.test", "1 Test Road", "9000000000", "AAAAA0000A",
                     "Made Up", "ARN-0000", "9990001", "made-up description"):  # fmt: skip
        assert personal not in kept


def test_folio_is_hashed_with_a_key() -> None:
    digest, last4 = folio_digest(FOLIO, KEY)
    assert last4 == "0123"  # slashes and spaces ignored
    assert digest == folio_digest("9990001 / 23", KEY)[0]
    assert digest != folio_digest(FOLIO, b"j" * 32)[0]
    assert digest != folio_digest("9990001/24", KEY)[0]
    assert len(digest) == 64


# ------------------------------------------------------------- refused


def test_a_statement_that_does_not_start_from_zero_is_refused() -> None:
    data = statement(transactions_after_opening_10(), open_units="10", close_units="59.995")
    [reason] = reasons(data)
    assert "opens with 10 units" in reason and "older history is missing" in reason


def test_units_that_do_not_reconcile_are_refused() -> None:
    [reason] = reasons(statement(close_units="50.000"))
    assert (
        "units do not reconcile: 0 + transactions = 49.995, but the statement closes at 50.000"
        in reason
    )


def test_a_running_balance_that_disagrees_is_refused() -> None:
    wrong = good_transactions()
    wrong[2] = tx(20, T.REDEMPTION, "3000.00", "-50.000", "60.0000", "50.995")
    [reason] = reasons(statement(wrong))
    assert "running balance is 50.995, our sum is 49.995" in reason


@pytest.mark.parametrize("kind", [T.UNKNOWN, T.MISC, T.GIFT_IN, T.BONUS, T.REVERSAL])
def test_transaction_types_we_do_not_handle_are_refused(kind: TransactionType) -> None:
    extra = [*good_transactions(), tx(25, kind, "10.00", None, None, None)]
    [reason] = reasons(statement(extra))
    assert f"transaction type {kind.value} is not handled yet" in reason


def test_unit_signs_are_checked() -> None:
    flipped = [
        tx(2, T.PURCHASE, "5000.00", "-100.000", "50.0000", "-100.000"),
        tx(20, T.REDEMPTION, "3000.00", "100.000", "60.0000", "0.000"),
    ]
    found = reasons(statement(flipped, close_units="0"))
    assert any("PURCHASE with -100.000 units (should be positive)" in r for r in found)
    assert any("REDEMPTION with 100.000 units (should be negative)" in r for r in found)


def test_a_row_missing_its_amount_or_date_is_refused() -> None:
    bad = good_transactions()
    bad[0] = tx(2, T.PURCHASE_SIP, None, "99.995", "50.0000", "99.995")
    assert any("row 1: no amount" in r for r in reasons(statement(bad)))

    undated = good_transactions()
    undated[0] = undated[0].model_copy(update={"date": "not a date"})
    assert any(
        "row 1: the date 'not a date' could not be read" in r for r in reasons(statement(undated))
    )


def test_a_value_that_would_be_rounded_is_refused() -> None:
    bad = good_transactions()
    bad[0] = tx(2, T.PURCHASE_SIP, "5000.005", "99.995", "50.0000", "99.995")
    [reason] = reasons(statement(bad))
    assert "amount 5000.005 has more than 2 decimal places" in reason


def test_wrong_kinds_of_statement_are_refused() -> None:
    assert (
        "SUMMARY statement has no transactions"
        in reasons(statement(cas_type=CASFileType.SUMMARY))[0]
    )
    assert "NSDL statements are not supported" in reasons(statement(file_type=FileType.NSDL))[0]


def test_parser_warnings_are_refused() -> None:
    assert reasons(statement(warnings=["row dropped"])) == ["the parser warned: row dropped"]


def test_every_problem_is_reported_not_just_the_first() -> None:
    data = statement(
        transactions_after_opening_10(),
        open_units="10",
        close_units="1",
        cas_type=CASFileType.SUMMARY,
    )
    found = reasons(data)
    assert len(found) == 3  # wrong kind of statement, non-zero opening, units do not reconcile
