"""XIRR: the one annual rate that makes dated cash flows balance to zero.

    0 = sum of CFi / (1 + r) ** (days_i / 365)

Money you put in is negative, money you get back (including today's value) is positive.
Nothing is rounded here; rounding is for display only. The 365-day year matches Excel and
Google Sheets. Conventions are recorded in DECISIONS 016, and the method is bisection, which
always converges once a sign change is bracketed (DECISIONS 020).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from itertools import pairwise

DAYS_PER_YEAR = 365
PRECISION = 28  # significant digits, fixed here so a caller's settings cannot change results
LOW_RATE = Decimal("-0.99")  # -99% a year: the lowest rate the search will try
HIGH_RATE = Decimal("10")  # 1000% a year: the highest rate the search will try
TOLERANCE = Decimal("0.000000000001")
MAX_STEPS = 300


@dataclass(frozen=True)
class CashFlow:
    """One dated cash flow. Negative = money in, positive = money out."""

    day: date
    amount: Decimal


def npv(flows: Sequence[CashFlow], rate: Decimal) -> Decimal:
    """Present value of the flows at `rate`, measured from the first flow's date."""
    if not flows:
        raise ValueError("no cash flows")
    start = flows[0].day
    with localcontext() as context:
        context.prec = PRECISION
        total = Decimal(0)
        for flow in flows:
            years = Decimal((flow.day - start).days) / Decimal(DAYS_PER_YEAR)
            total += flow.amount / (1 + rate) ** years
        return total


def xirr(flows: Sequence[CashFlow]) -> Decimal:
    """The annual rate r with npv(flows, r) = 0, as a fraction (0.08 means 8%).

    Refuses lists that cannot have a meaningful rate: fewer than two flows, dates out of order,
    or no money in or no money out.
    """
    if len(flows) < 2:
        raise ValueError("XIRR needs at least two cash flows")
    if any(later.day < earlier.day for earlier, later in pairwise(flows)):
        raise ValueError("cash flows must be in date order")
    if not any(flow.amount < 0 for flow in flows) or not any(flow.amount > 0 for flow in flows):
        raise ValueError("XIRR needs at least one money-in and one money-out flow")

    low, high = LOW_RATE, HIGH_RATE
    low_value = npv(flows, low)
    if low_value * npv(flows, high) > 0:
        raise ValueError("no annual rate between -99% and 1000% balances these flows")

    for _ in range(MAX_STEPS):
        middle = (low + high) / 2
        middle_value = npv(flows, middle)
        if middle_value == 0:
            return middle
        if low_value * middle_value < 0:
            high = middle
        else:
            low, low_value = middle, middle_value
        if high - low < TOLERANCE:
            break
    return (low + high) / 2
