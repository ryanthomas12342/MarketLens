"""Point-to-point returns and CAGR from a series of NAVs.

Returns are fractions, not percentages: 0.5 means 50%. Nothing is rounded here; rounding is
for display only. The conventions (365-day year, 7-day lookback, annualise from 1 year up)
are recorded in DECISIONS 016.
"""

from bisect import bisect_right
from calendar import monthrange
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, localcontext
from enum import StrEnum
from itertools import pairwise

DAYS_PER_YEAR = 365
MAX_LOOKBACK_DAYS = 7
PRECISION = 28  # significant digits, set here so a caller's own settings cannot change results


@dataclass(frozen=True)
class NavPoint:
    """One scheme's NAV on one date."""

    nav_date: date
    nav: Decimal


@dataclass(frozen=True)
class Period:
    """A trailing period, in calendar months."""

    label: str
    months: int

    @property
    def annualised(self) -> bool:
        """Industry practice: absolute return below one year, CAGR from one year up."""
        return self.months >= 12


STANDARD_PERIODS = (
    Period("1M", 1),
    Period("3M", 3),
    Period("6M", 6),
    Period("1Y", 12),
    Period("3Y", 36),
    Period("5Y", 60),
)


class Status(StrEnum):
    OK = "ok"
    INSUFFICIENT_HISTORY = "insufficient_history"  # our data starts after the start date
    NO_NAV_NEAR_START = "no_nav_near_start"  # a gap longer than the lookback limit


class Method(StrEnum):
    ABSOLUTE = "absolute"
    CAGR = "cagr"


@dataclass(frozen=True)
class TrailingReturn:
    """One period's return, with everything needed to recalculate it by hand.

    `start`, `days` and `value` are None unless `status` is OK.
    """

    period: Period
    method: Method
    status: Status
    target_date: date  # the calendar date asked for; start.nav_date is the one used
    end: NavPoint
    start: NavPoint | None = None
    days: int | None = None
    value: Decimal | None = None


def absolute_return(start_nav: Decimal, end_nav: Decimal) -> Decimal:
    """Total growth between two NAVs: end / start - 1."""
    _require_positive(start_nav, end_nav)
    with localcontext() as context:
        context.prec = PRECISION
        return end_nav / start_nav - 1


def cagr(start_nav: Decimal, end_nav: Decimal, days: int) -> Decimal:
    """The constant yearly rate that turns start into end: (end / start) ** (365 / days) - 1."""
    _require_positive(start_nav, end_nav)
    if days <= 0:
        raise ValueError(f"days must be positive, got {days}")
    with localcontext() as context:
        context.prec = PRECISION
        exponent = Decimal(DAYS_PER_YEAR) / Decimal(days)
        return (end_nav / start_nav) ** exponent - 1


def subtract_months(day: date, months: int) -> date:
    """The same day `months` earlier, or that month's last day if it is shorter."""
    if months < 0:
        raise ValueError(f"months must not be negative, got {months}")
    year, month_index = divmod(day.year * 12 + day.month - 1 - months, 12)
    month = month_index + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def nav_on_or_before(
    series: Sequence[NavPoint], target: date, max_lookback_days: int = MAX_LOOKBACK_DAYS
) -> NavPoint | None:
    """The last NAV on or before `target`, or None if there is none within the lookback.

    `series` must be in date order.
    """
    position = bisect_right(series, target, key=lambda point: point.nav_date)
    if position == 0:
        return None
    point = series[position - 1]
    if target - point.nav_date > timedelta(days=max_lookback_days):
        return None
    return point


def trailing_returns(
    series: Sequence[NavPoint], periods: Sequence[Period] = STANDARD_PERIODS
) -> list[TrailingReturn]:
    """Returns for each period, ending at the newest NAV in `series` (not at today's date)."""
    if not series:
        raise ValueError("no NAVs to calculate returns from")
    if any(later.nav_date <= earlier.nav_date for earlier, later in pairwise(series)):
        raise ValueError("NAVs must be in date order with one NAV per date")
    return [_trailing_return(series, period) for period in periods]


def _trailing_return(series: Sequence[NavPoint], period: Period) -> TrailingReturn:
    end = series[-1]
    target = subtract_months(end.nav_date, period.months)
    method = Method.CAGR if period.annualised else Method.ABSOLUTE
    start = nav_on_or_before(series, target)
    if start is None:
        starts_too_late = series[0].nav_date > target
        status = Status.INSUFFICIENT_HISTORY if starts_too_late else Status.NO_NAV_NEAR_START
        return TrailingReturn(period, method, status, target, end)

    days = (end.nav_date - start.nav_date).days
    value = (
        cagr(start.nav, end.nav, days)
        if method is Method.CAGR
        else absolute_return(start.nav, end.nav)
    )
    return TrailingReturn(period, method, Status.OK, target, end, start, days, value)


def _require_positive(*navs: Decimal) -> None:
    for nav in navs:
        if not nav > 0:
            raise ValueError(f"NAV must be positive, got {nav}")
