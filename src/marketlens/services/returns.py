"""Trailing returns for a scheme, read from the dbt marts.

    uv run python -m marketlens.services.returns 119018 [CODE ...]

Reads only. The arithmetic is in marketlens.analytics.returns, and the check for NAVs we may have
missed is in marketlens.analytics.nav_gaps.
"""

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import Engine, create_engine, text

from marketlens.analytics.nav_gaps import HistoryFetch, unconfirmed_days
from marketlens.analytics.returns import Method, NavPoint, Status, TrailingReturn, trailing_returns
from marketlens.config import database_url

SCHEME_SQL = text("""
    SELECT scheme_name, plan_type, option_class, option_raw, category_clean, is_recently_priced
    FROM marts.dim_scheme
    WHERE scheme_code = :scheme_code
""")
NAV_SQL = text("""
    SELECT nav_date, nav, source
    FROM marts.fct_nav_daily
    WHERE scheme_code = :scheme_code
    ORDER BY nav_date
""")
FETCH_SQL = text("""
    SELECT from_date, to_date, fetched_on, rejected_count
    FROM staging.stg_history_fetch
    WHERE scheme_code = :scheme_code
""")

EXPLANATIONS = {
    Status.INSUFFICIENT_HISTORY: "insufficient history",
    Status.NO_NAV_NEAR_START: "no NAV near the start date",
}
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")  # not strftime: that follows locale


class ReturnsUnavailableError(Exception):
    """We will not give a return for this scheme; the message says why."""


@dataclass(frozen=True)
class SchemeReturns:
    scheme_code: int
    scheme_name: str
    plan_type: str
    option_class: str
    category: str
    is_recently_priced: bool
    as_of: date  # the scheme's newest NAV date, not today
    returns: list[TrailingReturn]
    nav_sources: Mapping[date, str]  # which AMFI feed each start and end NAV came from
    gaps: Mapping[date, "Gap"]  # by target date: days whose NAV we may have missed


@dataclass(frozen=True)
class Gap:
    """Expected NAV dates we have no NAV for and never asked AMFI about."""

    days: list[date]
    ask_from: date  # the NAVs we hold on each side: asking for this range settles the gap
    ask_to: date


def scheme_returns(engine: Engine, scheme_code: int) -> SchemeReturns:
    """Trailing returns of one scheme. Raises ReturnsUnavailableError with the reason if refused."""
    with engine.connect() as connection:
        scheme = connection.execute(SCHEME_SQL, {"scheme_code": scheme_code}).one_or_none()
        if scheme is None:
            raise ReturnsUnavailableError(f"scheme {scheme_code} is not in our data")
        if scheme.option_class != "Growth":
            raise ReturnsUnavailableError(
                f"scheme {scheme_code} ({scheme.scheme_name}) has option {scheme.option_raw!r}, "
                f"classed as {scheme.option_class}. A return from NAVs alone is only right for the "
                "Growth option: other options may pay money out, which lowers the NAV, and we "
                "hold no payout records."
            )
        rows = connection.execute(NAV_SQL, {"scheme_code": scheme_code}).all()
        fetches = [
            HistoryFetch(row.from_date, row.to_date, row.fetched_on, row.rejected_count)
            for row in connection.execute(FETCH_SQL, {"scheme_code": scheme_code})
        ]

    results = trailing_returns([NavPoint(row.nav_date, row.nav) for row in rows])
    used = {p.nav_date for r in results for p in (r.start, r.end) if p is not None}
    return SchemeReturns(
        scheme_code=scheme_code,
        scheme_name=scheme.scheme_name,
        plan_type=scheme.plan_type,
        option_class=scheme.option_class,
        category=scheme.category_clean,
        is_recently_priced=scheme.is_recently_priced,
        as_of=rows[-1].nav_date,
        returns=results,
        nav_sources={row.nav_date: row.source for row in rows if row.nav_date in used},
        gaps=_find_gaps(results, [row.nav_date for row in rows], fetches),
    )


def _find_gaps(
    results: list[TrailingReturn], nav_dates: list[date], fetches: list[HistoryFetch]
) -> dict[date, Gap]:
    known = set(nav_dates)
    gaps = {}
    for item in results:
        if item.start is None:
            continue
        days = unconfirmed_days(item.start.nav_date, item.target_date, known, fetches)
        if days:
            next_nav = next(day for day in nav_dates if day > item.target_date)
            gaps[item.target_date] = Gap(days, item.start.nav_date, next_nav)
    return gaps


def format_day(day: date) -> str:
    return f"{day} {WEEKDAYS[day.weekday()]}"


def format_percent(value: Decimal) -> str:
    rounded = (value * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{rounded + 0}%"  # + 0 turns a rounded "-0.00" into "0.00"


def format_report(result: SchemeReturns) -> str:
    end = result.returns[0].end
    lines = [
        f"{result.scheme_code}  {result.scheme_name}",
        f"  {result.plan_type} plan, {result.option_class} option | {result.category}",
        f"  As of {result.as_of}: NAV {end.nav} ({result.nav_sources[end.nav_date]})",
    ]
    if not result.is_recently_priced:
        lines.append("  WARNING: this scheme's newest NAV is old; it may have ended.")
    for item in result.returns:
        if item.status is not Status.OK or item.start is None or item.value is None:
            why = EXPLANATIONS[item.status]
            lines.append(
                f"  {item.period.label}  {'-':>8}  {why} (asked for {format_day(item.target_date)})"
            )
            continue
        kind = "CAGR" if item.method is Method.CAGR else "absolute"
        lines.append(
            f"  {item.period.label}  {format_percent(item.value):>8}  {kind:<8}  "
            f"asked for {format_day(item.target_date)}, used {format_day(item.start.nav_date)}: "
            f"NAV {item.start.nav} ({result.nav_sources[item.start.nav_date]}), {item.days} days"
        )
        gap = result.gaps.get(item.target_date)
        if gap:
            missing = ", ".join(format_day(day) for day in gap.days)
            lines.append(
                f"      CHECK: no NAV held for {missing}. It may be a holiday or a NAV we missed, "
                "so this return may start from the wrong date. To settle it, run this and then "
                "dbt build:\n"
                f"        uv run python -m marketlens.ingestion.history {result.scheme_code} "
                f"{gap.ask_from} {gap.ask_to}"
            )
    lines.append(
        "  Source: AMFI, via marts.fct_nav_daily. Past returns do not predict future ones."
    )
    return "\n".join(lines)


def parse_code(argument: str) -> int:
    if not (argument.isascii() and argument.isdigit()):
        raise ReturnsUnavailableError(f"{argument!r} is not a scheme code (digits only)")
    return int(argument)


def run(arguments: list[str]) -> None:
    if not arguments:
        raise SystemExit("usage: python -m marketlens.services.returns CODE [CODE ...]")
    engine = create_engine(database_url())
    refused = 0
    for argument in arguments:
        try:
            print(format_report(scheme_returns(engine, parse_code(argument))))
        except ReturnsUnavailableError as reason:
            refused += 1
            print(f"REFUSED: {reason}")
        print()
    if refused:
        raise SystemExit(f"{refused} scheme(s) refused")


if __name__ == "__main__":
    run(sys.argv[1:])
