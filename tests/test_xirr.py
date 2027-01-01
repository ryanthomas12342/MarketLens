"""XIRR: the money-weighted annual rate for dated cash flows.

Hand-checkable cases come first. Two-flow cases have exact answers and must equal CAGR,
because with only one money-in and one money-out, XIRR and CAGR are the same thing.
"""

from datetime import date
from decimal import Decimal

import pytest

from marketlens.analytics.returns import cagr
from marketlens.analytics.xirr import CashFlow, npv, xirr

D = Decimal


def test_one_year_doubling_is_ten_percent() -> None:
    # 1000 out, 1100 back after exactly 365 days: (1100 / 1000) ** (365 / 365) - 1 = 0.10
    flows = [CashFlow(date(2026, 1, 1), D("-1000")), CashFlow(date(2027, 1, 1), D("1100"))]
    assert xirr(flows) == pytest.approx(D("0.10"), abs=D("0.0000001"))


def test_two_year_compounding_is_ten_percent_a_year() -> None:
    # 1000 becomes 1210 after 730 days: 1.1 * 1.1 = 1.21, so the yearly rate is 10%
    flows = [CashFlow(date(2026, 1, 1), D("-1000")), CashFlow(date(2028, 1, 1), D("1210"))]
    assert xirr(flows) == pytest.approx(D("0.10"), abs=D("0.0000001"))


def test_two_flows_match_cagr() -> None:
    start, end = date(2026, 1, 1), date(2026, 7, 2)
    days = (end - start).days
    flows = [CashFlow(start, D("-1000")), CashFlow(end, D("1100"))]
    assert xirr(flows) == pytest.approx(cagr(D("1000"), D("1100"), days), abs=D("0.0000001"))


def test_worked_example_from_the_lesson() -> None:
    # Invest 10,000 on 1 Jan 2026, add 5,000 on 1 Jul 2026, worth 16,000 on 1 Jan 2027.
    # The scratch script gave 8.0177% a year. Spreadsheet confirmation is still pending.
    flows = [
        CashFlow(date(2026, 1, 1), D("-10000")),
        CashFlow(date(2026, 7, 1), D("-5000")),
        CashFlow(date(2027, 1, 1), D("16000")),
    ]
    assert xirr(flows) == pytest.approx(D("0.080177"), abs=D("0.000001"))


def test_npv_at_the_answer_is_zero() -> None:
    flows = [
        CashFlow(date(2026, 1, 1), D("-10000")),
        CashFlow(date(2026, 7, 1), D("-5000")),
        CashFlow(date(2027, 1, 1), D("16000")),
    ]
    rate = xirr(flows)
    assert abs(npv(flows, rate)) < D("0.000001")


def test_a_loss_gives_a_negative_rate() -> None:
    flows = [CashFlow(date(2026, 1, 1), D("-1000")), CashFlow(date(2027, 1, 1), D("900"))]
    assert xirr(flows) == pytest.approx(D("-0.10"), abs=D("0.0000001"))


def test_refuses_a_list_with_the_inflow_listed_first() -> None:
    # Same flows as the worked example, listed with the inflow first in the list.
    flows = [
        CashFlow(date(2027, 1, 1), D("16000")),
        CashFlow(date(2026, 1, 1), D("-10000")),
        CashFlow(date(2026, 7, 1), D("-5000")),
    ]
    with pytest.raises(ValueError, match="date order"):
        xirr(flows)


def test_refuses_when_there_are_no_money_out_flows() -> None:
    flows = [CashFlow(date(2026, 1, 1), D("100")), CashFlow(date(2027, 1, 1), D("200"))]
    with pytest.raises(ValueError, match="at least one"):
        xirr(flows)


def test_refuses_when_there_are_no_money_in_flows() -> None:
    flows = [CashFlow(date(2026, 1, 1), D("-100")), CashFlow(date(2027, 1, 1), D("-200"))]
    with pytest.raises(ValueError, match="at least one"):
        xirr(flows)


def test_refuses_fewer_than_two_flows() -> None:
    with pytest.raises(ValueError, match="at least two"):
        xirr([CashFlow(date(2026, 1, 1), D("-100"))])


def test_refuses_dates_out_of_order() -> None:
    flows = [CashFlow(date(2027, 1, 1), D("1100")), CashFlow(date(2026, 1, 1), D("-1000"))]
    with pytest.raises(ValueError, match="date order"):
        xirr(flows)


def test_same_day_flows_are_allowed_and_netted_in_the_equation() -> None:
    # Two flows on one day add up. Buy 1000 and buy 500 on day 0, worth 1650 a year later.
    flows = [
        CashFlow(date(2026, 1, 1), D("-1000")),
        CashFlow(date(2026, 1, 1), D("-500")),
        CashFlow(date(2027, 1, 1), D("1650")),
    ]
    assert xirr(flows) == pytest.approx(D("0.10"), abs=D("0.0000001"))
