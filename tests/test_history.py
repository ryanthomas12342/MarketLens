"""Unit tests for the history parser and window splitting. Synthetic JSON, no network or DB."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from marketlens.ingestion.history import (
    MAX_WINDOW_DAYS,
    history_url,
    parse_history,
    read_watchlist,
    windows,
)

FROM, TO, TODAY = date(2026, 12, 1), date(2026, 12, 18), date(2026, 12, 19)


def record(day: str, nav: Any = 10.5, **extra: Any) -> dict[str, Any]:
    base = {
        "date": day,
        "nav": nav,
        "upload_time": f"{day}T22:30:00.000Z",
        "upload_time_display": "ignored",
        "repurchase": "",
        "reissue": "",
        "Plan": "Direct Plan",
        "Option": "Growth Option",
    }
    return {**base, **extra}


def response(*records: dict[str, Any], groups: int = 1) -> bytes:
    """Build a response. NAVs written as floats here are emitted as plain JSON numbers."""
    group = {"nav_name": "Example Fund - Direct - Growth", "historical_records": list(records)}
    data = {
        "mf_name": "Example Mutual Fund",
        "scheme_name": "Example Fund",
        "date_range": "From 01-Dec-2026 to 18-Dec-2026",
        "nav_groups": [group] * groups,
    }
    return json.dumps({"data": data}).encode()


def parse(content: bytes) -> Any:
    return parse_history(content, scheme_code=100001, from_date=FROM, to_date=TO, today=TODAY)


def test_valid_records_are_parsed_with_decimal_navs() -> None:
    result = parse(response(record("2026-12-01", 14.2504), record("2026-12-02", 14.1984)))
    assert [r.nav for r in result.records] == [Decimal("14.2504"), Decimal("14.1984")]
    assert not result.rejected
    first = result.records[0]
    assert first.scheme_code == 100001
    assert first.nav_date == date(2026, 12, 1)
    assert first.mf_name == "Example Mutual Fund"
    assert (first.plan, first.option) == ("Direct Plan", "Growth Option")
    assert first.published_at == datetime(2026, 12, 1, 22, 30, tzinfo=UTC)


def test_nav_is_never_a_binary_float() -> None:
    # 0.1 + 0.2 style trouble: the parsed value must be exactly what the text said.
    content = response(record("2026-12-01", 0)).replace(b'"nav": 0', b'"nav": 10.1')
    assert parse(content).records[0].nav == Decimal("10.1")


def test_integer_nav_is_accepted() -> None:
    assert parse(response(record("2026-12-01", 12))).records[0].nav == Decimal(12)


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (record("2026-12-01", 0), "zero or negative"),
        (record("2026-12-01", -3.5), "zero or negative"),
        (record("2026-12-01", "10.5"), "not a number"),
        (record("2026-12-01", None), "not a number"),
        (record("2026-12-01", True), "not a number"),
        (record("2026-12-01", 10.1234567), "more than 6 decimal places"),
        (record("01-12-2026"), "not YYYY-MM-DD"),
        (record("2026-13-40"), "not YYYY-MM-DD"),
        (record("2026-11-30"), "outside the requested window"),
        (record("2026-12-19"), "outside the requested window"),
        (record("2026-12-01", repurchase="9.9"), "repurchase/reissue"),
        (record("2026-12-01", upload_time="yesterday"), "upload_time"),
    ],
)
def test_bad_records_are_rejected_with_a_reason_not_dropped(
    bad: dict[str, Any], reason: str
) -> None:
    result = parse(response(bad, record("2026-12-02")))
    assert len(result.records) == 1  # the good one survives
    assert len(result.rejected) == 1
    assert reason in result.rejected[0].reason
    assert result.rejected[0].line_number == 1  # position in the response, 1-based


def test_future_dated_record_is_rejected() -> None:
    far = parse_history(
        response(record("2026-12-30")),
        scheme_code=1,
        from_date=FROM,
        to_date=date(2026, 12, 31),
        today=TODAY,
    )
    assert far.rejected[0].reason == "date is in the future"


def test_duplicate_date_keeps_first_and_rejects_second() -> None:
    result = parse(response(record("2026-12-01", 10.0), record("2026-12-01", 11.0)))
    assert [r.nav for r in result.records] == [Decimal("10.0")]
    assert result.rejected[0].reason == "duplicate date in response"


def test_empty_window_is_valid_not_an_error() -> None:
    result = parse(response())
    assert not result.records
    assert not result.rejected


@pytest.mark.parametrize(
    "content",
    [
        b"not json at all",
        b"{}",
        json.dumps({"data": {"mf_name": "x", "scheme_name": "y"}}).encode(),
        json.dumps({"data": {"mf_name": "x", "scheme_name": "y", "nav_groups": {}}}).encode(),
        b'{"data": {"mf_name": "x", "scheme_name": "y", "nav_groups": [{}]}}',
        b'{"data": {"mf_name": "x", "scheme_name": "y", "nav_groups": [], "n": NaN}}',
    ],
)
def test_unexpected_shape_fails_loudly(content: bytes) -> None:
    with pytest.raises(ValueError, match=r"unexpected history response shape|NaN"):
        parse(content)


def test_url_matches_the_request_the_amfi_page_makes() -> None:
    assert history_url(149373, date(2026, 9, 20), date(2026, 12, 18)) == (
        "https://www.amfiindia.com/api/nav-history?query_type=historical_period"
        "&from_date=2026-09-20&to_date=2026-12-18&sd_id=149373"
    )


def test_short_range_is_a_single_window() -> None:
    assert windows(date(2026, 1, 1), date(2026, 3, 1)) == [(date(2026, 1, 1), date(2026, 3, 1))]


def test_exactly_one_tested_window_is_not_split() -> None:
    # 19-Dec-2025 .. 18-Dec-2026 is the span we actually tested against AMFI.
    assert windows(date(2025, 12, 19), date(2026, 12, 18)) == [
        (date(2025, 12, 19), date(2026, 12, 18))
    ]


def test_long_range_splits_without_gaps_or_overlaps() -> None:
    start, end = date(2021, 1, 1), date(2026, 12, 18)
    parts = windows(start, end)
    assert parts[0][0] == start
    assert parts[-1][1] == end
    for (_, previous_end), (next_start, _) in pairwise(parts):
        assert (next_start - previous_end).days == 1
    assert all((b - a).days + 1 <= MAX_WINDOW_DAYS for a, b in parts)


def test_end_before_start_is_an_error() -> None:
    with pytest.raises(ValueError, match="before start"):
        windows(date(2026, 2, 1), date(2026, 1, 1))


def test_watchlist_reader_accepts_a_valid_file(tmp_path: Path) -> None:
    path = tmp_path / "w.csv"
    path.write_text("scheme_code,scheme_name,reason\n1,Fund A,why\n2,Fund B,because\n")
    entries = read_watchlist(path)
    assert [(e.scheme_code, e.scheme_name) for e in entries] == [(1, "Fund A"), (2, "Fund B")]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("code,name,why\n1,A,x\n", "header must be"),
        ("scheme_code,scheme_name,reason\nabc,A,x\n", "line 2: bad scheme_code"),
        ("scheme_code,scheme_name,reason\n1,A,x\n1,B,y\n", "duplicate scheme_code"),
    ],
)
def test_watchlist_reader_rejects_bad_files(tmp_path: Path, text: str, message: str) -> None:
    path = tmp_path / "w.csv"
    path.write_text(text)
    with pytest.raises(ValueError, match=message):
        read_watchlist(path)


def test_the_committed_watchlist_is_valid() -> None:
    entries = read_watchlist()
    assert len(entries) == 12
    assert 149373 in {e.scheme_code for e in entries}
