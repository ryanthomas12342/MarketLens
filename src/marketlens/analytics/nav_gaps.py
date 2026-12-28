"""Was a date without a NAV a day with no price, or a day missing from our data?

A return for a date without a NAV uses the last NAV before it. That is right for a holiday and
wrong if AMFI published a NAV we never downloaded. Comparing with other schemes cannot settle it:
if the PC was off, every scheme is missing that day. So the evidence used is our own requests.
See DECISIONS 017.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, timedelta

WEEKEND_HABIT_DAYS = 28


@dataclass(frozen=True)
class HistoryFetch:
    """One history request for a scheme: the dates asked for (inclusive) and the day we asked."""

    from_date: date
    to_date: date
    fetched_on: date
    rejected_count: int

    def proves_no_nav(self, day: date) -> bool:
        """True if this request would have given us `day`'s NAV, had there been one.

        Asking on the day itself proves nothing (NAVs come out at night). Nor does a response
        with rejected rows: one of them may have b  een that day's NAV.
        """
        return (
            self.from_date <= day <= self.to_date
            and self.fetched_on > day
            and self.rejected_count == 0
        )


def nav_expected(day: date, nav_dates: Collection[date]) -> bool:
    """Would this scheme normally publish a NAV on `day`?

    Every weekday counts, since we hold no holiday calendar. A weekend counts only if the scheme
    (a liquid fund, say) had a weekend NAV in the previous 28 days.
    """
    if not _is_weekend(day):
        return True
    recent = (day - timedelta(days=n) for n in range(1, WEEKEND_HABIT_DAYS + 1))
    return any(_is_weekend(earlier) and earlier in nav_dates for earlier in recent)


def unconfirmed_days(
    used: date, target: date, nav_dates: Collection[date], fetches: Iterable[HistoryFetch]
) -> list[date]:
    """Days after `used`, up to `target`, when a NAV was expected and we cannot show there was none.

    `nav_dates` are the scheme's NAV dates; pass a set, because it is searched repeatedly.
    """
    fetches = list(fetches)
    skipped = (used + timedelta(days=n) for n in range(1, (target - used).days + 1))
    return [
        day
        for day in skipped
        if nav_expected(day, nav_dates) and not any(f.proves_no_nav(day) for f in fetches)
    ]


def _is_weekend(day: date) -> bool:
    return day.isoweekday() >= 6
