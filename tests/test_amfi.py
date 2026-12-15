"""Tests for the AMFI parser. All data here is synthetic: no network, same result every run."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from marketlens.ingestion.amfi import EXPECTED_HEADER, ParseResult, parse_nav_file, save_raw

TODAY = date(2026, 12, 11)
GOOD_ROW = "100001;INF000000001;-;Example Fund;Direct Plan;Growth;25.5080;10-Dec-2026"


def parse(*rows: str) -> ParseResult:
    """Wrap rows in the headings that a real file would have."""
    text = "\n".join(
        [EXPECTED_HEADER, " ", "Open Ended Schemes(Equity)", " ", "Example Mutual Fund", *rows]
    )
    return parse_nav_file(text, today=TODAY)


def test_parses_a_good_row_with_its_headings() -> None:
    result = parse(GOOD_ROW)

    assert result.rejected == []
    [record] = result.records
    assert record.scheme_code == 100001
    assert record.nav == Decimal("25.5080")
    assert record.nav_date == date(2026, 12, 10)
    assert record.amc == "Example Mutual Fund"
    assert record.category == "Open Ended Schemes(Equity)"
    assert record.isin_reinvestment is None  # "-" means missing


def test_blank_plan_is_stored_as_missing_not_guessed() -> None:
    result = parse("100001;INF000000001;-;Example Fund;;;25.5080;10-Dec-2026")

    assert result.records[0].plan is None
    assert result.records[0].option is None


@pytest.mark.parametrize(
    ("nav", "nav_date", "reason"),
    [
        ("0.0000", "10-Dec-2026", "NAV is zero or negative"),
        ("-5.1", "10-Dec-2026", "NAV is zero or negative"),
        ("N.A.", "10-Dec-2026", "NAV is not a number"),
        ("NaN", "10-Dec-2026", "NAV is not a number"),
        ("25.50", "2026-12-10", "date is not in DD-Mon-YYYY format"),
        ("25.50", "12-Dec-2026", "date is in the future"),
    ],
)
def test_rejects_bad_values_with_a_reason(nav: str, nav_date: str, reason: str) -> None:
    result = parse(f"100001;INF000000001;-;Example Fund;Direct Plan;Growth;{nav};{nav_date}")

    assert result.records == []
    assert [row.reason for row in result.rejected] == [reason]


def test_rejects_row_with_missing_fields() -> None:
    result = parse("100001;Example Fund;25.50")

    assert result.rejected[0].reason == "expected 8 fields, found 3"


def test_rejects_duplicate_but_keeps_the_first() -> None:
    result = parse(GOOD_ROW, GOOD_ROW)

    assert len(result.records) == 1
    assert result.rejected[0].reason == "duplicate scheme code and date"


def test_changed_header_fails_loudly() -> None:
    with pytest.raises(ValueError, match="format may have changed"):
        parse_nav_file("Scheme Code;Net Asset Value;Date", today=TODAY)


def test_save_raw_keeps_bytes_exactly_and_never_overwrites(tmp_path: Path) -> None:
    content = b"line one\r\nline two \r\n"
    fetched_at = datetime(2026, 12, 11, 9, 30, tzinfo=UTC)

    path = save_raw(content, fetched_at, raw_dir=tmp_path)

    assert path.read_bytes() == content
    with pytest.raises(FileExistsError):
        save_raw(b"different", fetched_at, raw_dir=tmp_path)


def test_amc_carries_over_to_the_next_category() -> None:
    result = parse(
        GOOD_ROW,
        "Open Ended Schemes(Debt)",
        "100002;INF000000002;-;Example Debt Fund;Direct Plan;Growth;12.50;10-Dec-2026",
    )

    assert result.rejected == []
    assert result.records[1].amc == "Example Mutual Fund"
    assert result.records[1].category == "Open Ended Schemes(Debt)"


@pytest.mark.parametrize(
    ("category", "nav_date", "accepted"),
    [
        ("Open Ended Schemes(Debt Scheme - Liquid Fund)", "13-Dec-2026", True),
        ("Open Ended Schemes(Debt Scheme - Overnight Fund)", "15-Dec-2026", True),
        ("Open Ended Schemes(Debt Scheme - Liquid Fund)", "16-Dec-2026", False),
        ("Open Ended Schemes(Equity)", "13-Dec-2026", False),
    ],
)
def test_only_daily_accrual_funds_may_be_dated_ahead(
    category: str, nav_date: str, accepted: bool
) -> None:
    result = parse(category, f"100001;INF000000001;-;Example Fund;;;1005.0;{nav_date}")

    assert len(result.records) == int(accepted)
