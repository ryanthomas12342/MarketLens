"""Telling a day without a price from a day missing from our data."""

from datetime import date

import pytest

from marketlens.analytics.nav_gaps import HistoryFetch, nav_expected, unconfirmed_days

THU, FRI, SAT, SUN, MON, TUE = (date(2026, 12, day) for day in (17, 18, 19, 20, 21, 22))


def fetch(start: date, end: date, on: date, rejected: int = 0) -> HistoryFetch:
    return HistoryFetch(start, end, on, rejected)


def test_target_with_its_own_nav_has_nothing_to_confirm() -> None:
    assert unconfirmed_days(FRI, FRI, {FRI}, []) == []


def test_weekend_is_not_expected_for_a_weekday_fund() -> None:
    assert unconfirmed_days(FRI, SUN, {THU, FRI}, []) == []


def test_weekend_is_expected_if_the_fund_publishes_at_weekends() -> None:
    last_sunday = date(2026, 12, 13)
    assert nav_expected(SAT, {last_sunday, FRI})
    assert unconfirmed_days(FRI, SUN, {last_sunday, FRI}, []) == [SAT, SUN]


def test_an_old_weekend_nav_does_not_count_as_a_habit() -> None:
    assert nav_expected(SAT, {date(2026, 11, 21)})  # 28 days earlier
    assert not nav_expected(SAT, {date(2026, 11, 15)})


def test_weekdays_we_never_asked_about_are_unconfirmed() -> None:
    # The PC was off: nothing after Friday, for any scheme.
    assert unconfirmed_days(FRI, TUE, {FRI}, []) == [MON, TUE]


def test_asking_amfi_afterwards_confirms_a_holiday() -> None:
    assert unconfirmed_days(FRI, MON, {FRI}, [fetch(FRI, TUE, on=TUE)]) == []


@pytest.mark.parametrize(
    "request_made",
    [
        fetch(FRI, MON, on=MON),  # asked the same day, before the NAV may be out
        fetch(THU, SUN, on=TUE),  # stopped the day before
        fetch(TUE, TUE, on=date(2026, 12, 28)),  # started the day after
        fetch(FRI, TUE, on=date(2026, 12, 28), rejected=1),  # a rejected row may be Monday's NAV
    ],
)
def test_requests_that_prove_nothing(request_made: HistoryFetch) -> None:
    assert unconfirmed_days(FRI, MON, {FRI}, [request_made]) == [MON]
