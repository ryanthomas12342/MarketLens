"""Return calculations, checked against examples worked out separately (FINANCE_NOTES.md)."""

from datetime import date, timedelta
from decimal import Decimal, localcontext

import pytest

from marketlens.analytics.returns import (
    Method,
    NavPoint,
    Period,
    Status,
    absolute_return,
    cagr,
    nav_on_or_before,
    subtract_months,
    trailing_returns,
)

D = Decimal
ONE_MONTH = Period("1M", 1)
ONE_YEAR = Period("1Y", 12)


def percent(value: Decimal | None) -> Decimal:
    assert value is not None
    return (value * 100).quantize(D("0.01"))


def point(day: str, nav: str) -> NavPoint:
    return NavPoint(date.fromisoformat(day), D(nav))


# ------------------------------------------------------------- formulas


def test_absolute_return() -> None:
    assert absolute_return(D("100"), D("150")) == D("0.5")
    assert absolute_return(D("100"), D("75")) == D("-0.25")


def test_cagr_three_years() -> None:
    assert percent(cagr(D("100"), D("150"), 1095)) == D("14.47")


def test_cagr_exact_case() -> None:
    # 100 -> 110 -> 121: two years at exactly 10%.
    assert cagr(D("100"), D("121"), 730) == D("0.1")


def test_cagr_of_a_gain_then_an_equal_loss_is_negative() -> None:
    # +50% then -50%: the average of the yearly returns is 0%, but 100 became 75.
    assert percent(cagr(D("100"), D("75"), 730)) == D("-13.40")


def test_cagr_over_exactly_one_year_equals_the_absolute_return() -> None:
    assert cagr(D("80"), D("92"), 365) == absolute_return(D("80"), D("92"))


def test_annualising_91_days_inflates_a_small_gain() -> None:
    assert percent(absolute_return(D("100"), D("103"))) == D("3.00")
    assert percent(cagr(D("100"), D("103"), 91)) == D("12.59")


def test_result_does_not_depend_on_the_callers_decimal_settings() -> None:
    expected = cagr(D("100"), D("150"), 1095)
    with localcontext() as context:
        context.prec = 4
        assert cagr(D("100"), D("150"), 1095) == expected


@pytest.mark.parametrize(("start", "end"), [("0", "10"), ("10", "0"), ("-1", "10")])
def test_navs_must_be_positive(start: str, end: str) -> None:
    with pytest.raises(ValueError, match="NAV must be positive"):
        absolute_return(D(start), D(end))
    with pytest.raises(ValueError, match="NAV must be positive"):
        cagr(D(start), D(end), 365)


@pytest.mark.parametrize("days", [0, -1])
def test_cagr_needs_a_positive_number_of_days(days: int) -> None:
    with pytest.raises(ValueError, match="days must be positive"):
        cagr(D("100"), D("110"), days)


# ---------------------------------------------------------------- dates


@pytest.mark.parametrize(
    ("day", "months", "expected"),
    [
        ("2026-12-24", 12, "2025-12-24"),
        ("2026-12-24", 60, "2021-12-24"),
        ("2026-01-15", 1, "2025-12-15"),  # crosses a year
        ("2026-12-15", 12, "2025-12-15"),  # December stays December
        ("2026-05-31", 3, "2026-02-28"),  # February is shorter
        ("2024-05-31", 3, "2024-02-29"),  # and longer in a leap year
        ("2024-02-29", 12, "2023-02-28"),
        ("2026-05-31", 0, "2026-05-31"),
    ],
)
def test_subtract_months(day: str, months: int, expected: str) -> None:
    assert subtract_months(date.fromisoformat(day), months) == date.fromisoformat(expected)


def test_nav_on_or_before() -> None:
    friday, monday = point("2026-12-18", "10"), point("2026-12-21", "11")
    series = [friday, monday]
    assert nav_on_or_before(series, date(2026, 12, 21)) == monday  # exact date
    assert nav_on_or_before(series, date(2026, 12, 20)) == friday  # Sunday: never Monday's NAV
    assert nav_on_or_before(series, date(2026, 12, 17)) is None  # before all data


def test_lookback_limit_is_seven_days_inclusive() -> None:
    series = [point("2026-12-01", "10")]
    assert nav_on_or_before(series, date(2026, 12, 8)) == series[0]
    assert nav_on_or_before(series, date(2026, 12, 9)) is None


# ----------------------------------------------------- trailing returns


def test_trailing_return_records_what_it_used() -> None:
    # The target, 2025-12-21, is a Sunday, so Friday's NAV is used: 367 days, not 365.
    start, end = point("2025-12-19", "100"), point("2026-12-21", "112")
    [result] = trailing_returns([start, point("2025-12-22", "101"), end], [ONE_YEAR])

    assert result.status is Status.OK
    assert result.method is Method.CAGR
    assert result.target_date == date(2025, 12, 21)
    assert (result.start, result.end, result.days) == (start, end, 367)
    assert result.value == cagr(D("100"), D("112"), 367)


def test_periods_below_one_year_are_not_annualised() -> None:
    series = [point("2026-11-24", "100"), point("2026-12-24", "102")]
    [result] = trailing_returns(series, [ONE_MONTH])
    assert result.method is Method.ABSOLUTE
    assert result.value == D("0.02")


def test_too_little_history_gives_no_number() -> None:
    series = [point("2026-12-10", "100"), point("2026-12-24", "102")]
    [result] = trailing_returns(series, [ONE_YEAR])
    assert result.status is Status.INSUFFICIENT_HISTORY
    assert (result.start, result.days, result.value) == (None, None, None)


def test_a_long_gap_at_the_start_gives_no_number() -> None:
    series = [point("2025-12-01", "100"), point("2026-01-05", "101"), point("2026-12-24", "110")]
    [result] = trailing_returns(series, [ONE_YEAR])
    assert result.status is Status.NO_NAV_NEAR_START
    assert result.value is None


def test_standard_periods_on_a_daily_series() -> None:
    first = date(2021, 12, 24)
    days = (date(2026, 12, 24) - first).days
    series = [NavPoint(first + timedelta(days=n), D("100")) for n in range(days + 1)]
    results = trailing_returns(series)
    assert [r.period.label for r in results] == ["1M", "3M", "6M", "1Y", "3Y", "5Y"]
    assert [r.method for r in results] == [Method.ABSOLUTE] * 3 + [Method.CAGR] * 3
    assert all(r.status is Status.OK and r.value == 0 for r in results)  # flat NAV


def test_bad_series_are_refused() -> None:
    with pytest.raises(ValueError, match="no NAVs"):
        trailing_returns([])
    a, b = point("2026-12-01", "10"), point("2026-12-02", "11")
    for series in ([b, a], [a, a]):
        with pytest.raises(ValueError, match="date order"):
            trailing_returns(series)
