"""Integration tests: history fetch + load against a real Postgres. Synthetic data, fake fetch."""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, Row, text

from marketlens.ingestion.history import (
    WatchlistEntry,
    backfill_scheme,
    backfill_watchlist,
    fetch_and_load_window,
    history_url,
)

pytestmark = pytest.mark.integration

CODE = 100001
FROM, TO = date(2026, 12, 1), date(2026, 12, 10)
PAST = date(2026, 12, 20)  # "today" after the window, so the window is final
T1 = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 20, 11, 0, tzinfo=UTC)


def body(*navs: tuple[str, str]) -> bytes:
    records = [
        {
            "date": day,
            "nav": float(nav),  # emitted as a plain JSON number, as AMFI does
            "upload_time": f"{day}T22:30:00.000Z",
            "repurchase": "",
            "reissue": "",
            "Plan": "Direct Plan",
            "Option": "Growth Option",
        }
        for day, nav in navs
    ]
    group = {"nav_name": "Example - Direct - Growth", "historical_records": records}
    data = {"mf_name": "Example MF", "scheme_name": "Example Fund", "nav_groups": [group]}
    return json.dumps({"data": data}).encode()


class FakeFetch:
    """Stands in for the network and counts how often it is called.

    With echo_url=True each response mentions its own request URL in `date_range`, as the real
    API does, so different windows never produce byte-identical files.
    """

    def __init__(self, content: bytes, *, echo_url: bool = False) -> None:
        self.content = content
        self.echo_url = echo_url
        self.urls: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        if not self.echo_url:
            return self.content
        document = json.loads(self.content)
        document["data"]["date_range"] = url
        return json.dumps(document).encode()


def query(engine: Engine, sql: str) -> list[Row[Any]]:
    with engine.connect() as connection:
        return list(connection.execute(text(sql)))


def test_loads_history_with_provenance_and_saves_the_raw_response(
    engine: Engine, tmp_path: Path
) -> None:
    content = body(("2026-12-01", "10.5000"), ("2026-12-02", "10.7500"))
    outcome = fetch_and_load_window(
        engine, CODE, FROM, TO, today=PAST, now=T1, fetch=FakeFetch(content), raw_dir=tmp_path
    )

    assert (outcome.status, outcome.accepted, outcome.rejected) == ("loaded", 2, 0)
    rows = query(engine, "SELECT nav_date, nav, plan, published_at FROM raw.nav_history ORDER BY 1")
    assert [r.nav for r in rows] == [Decimal("10.500000"), Decimal("10.750000")]
    assert rows[0].plan == "Direct Plan"
    assert rows[0].published_at == datetime(2026, 12, 1, 22, 30, tzinfo=UTC)

    (file_row,) = query(engine, "SELECT * FROM raw.amfi_file")
    assert file_row.source_url == history_url(CODE, FROM, TO)
    assert file_row.sha256 == hashlib.sha256(content).hexdigest()
    assert file_row.fetched_at == T1
    assert (file_row.accepted_count, file_row.rejected_count) == (2, 0)
    assert Path(file_row.file_path).read_bytes() == content  # raw bytes kept unchanged


def test_a_finished_window_is_fetched_only_once(engine: Engine, tmp_path: Path) -> None:
    fetch = FakeFetch(body(("2026-12-01", "10.5")))
    first = fetch_and_load_window(
        engine, CODE, FROM, TO, today=PAST, now=T1, fetch=fetch, raw_dir=tmp_path
    )
    second = fetch_and_load_window(
        engine, CODE, FROM, TO, today=PAST, now=T2, fetch=fetch, raw_dir=tmp_path
    )

    assert (first.status, second.status) == ("loaded", "cached")
    assert len(fetch.urls) == 1  # the second call never touched the network
    assert query(engine, "SELECT count(*) FROM raw.amfi_file")[0][0] == 1


def test_an_open_window_is_refetched_and_identical_bytes_change_nothing(
    engine: Engine, tmp_path: Path
) -> None:
    fetch = FakeFetch(body(("2026-12-01", "10.5")))
    open_window_today = TO  # the window ends today, so it may still grow
    fetch_and_load_window(
        engine, CODE, FROM, TO, today=open_window_today, now=T1, fetch=fetch, raw_dir=tmp_path
    )
    again = fetch_and_load_window(
        engine, CODE, FROM, TO, today=open_window_today, now=T2, fetch=fetch, raw_dir=tmp_path
    )

    assert again.status == "unchanged"  # fetched again, but the same bytes were already loaded
    assert len(fetch.urls) == 2
    assert query(engine, "SELECT count(*) FROM raw.nav_history")[0][0] == 1


def test_rejects_are_recorded_with_reasons(engine: Engine, tmp_path: Path) -> None:
    fetch = FakeFetch(body(("2026-12-01", "10.5"), ("2026-12-02", "0"), ("2026-12-03", "11.0")))
    outcome = fetch_and_load_window(
        engine, CODE, FROM, TO, today=PAST, now=T1, fetch=fetch, raw_dir=tmp_path
    )

    assert (outcome.accepted, outcome.rejected) == (2, 1)
    (reject,) = query(engine, "SELECT line_number, reason FROM raw.amfi_rejected_row")
    assert reject.line_number == 2
    assert "zero or negative" in reject.reason


def test_history_never_touches_the_daily_nav_table(engine: Engine, tmp_path: Path) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO raw.amfi_file (id, source_url, fetched_at, sha256, file_path,"
                " accepted_count, rejected_count) VALUES (900, 'daily', now(), 'x', 'p', 1, 0)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO raw.nav (scheme_code, nav_date, nav, scheme_name, amc, category,"
                " isin_payout_or_growth, file_id) VALUES (:c, '2026-12-01', 99.0, 'Daily Name',"
                " 'Daily AMC', 'Daily Category', 'INF0001', 900)"
            ),
            {"c": CODE},
        )
    fetch_and_load_window(
        engine,
        CODE,
        FROM,
        TO,
        today=PAST,
        now=T1,
        fetch=FakeFetch(body(("2026-12-01", "10.5"))),
        raw_dir=tmp_path,
    )

    (daily,) = query(engine, "SELECT nav, category, isin_payout_or_growth FROM raw.nav")
    assert (daily.nav, daily.category, daily.isin_payout_or_growth) == (
        Decimal("99.000000"),
        "Daily Category",
        "INF0001",
    )


def test_an_older_fetch_cannot_overwrite_a_newer_one(engine: Engine, tmp_path: Path) -> None:
    open_window_today = TO
    newer = FakeFetch(body(("2026-12-01", "11.0000")))
    older = FakeFetch(body(("2026-12-01", "10.0000")))
    fetch_and_load_window(
        engine, CODE, FROM, TO, today=open_window_today, now=T2, fetch=newer, raw_dir=tmp_path
    )
    fetch_and_load_window(
        engine, CODE, FROM, TO, today=open_window_today, now=T1, fetch=older, raw_dir=tmp_path
    )

    (row,) = query(engine, "SELECT nav FROM raw.nav_history")
    assert row.nav == Decimal("11.000000")


def test_a_malformed_response_loads_nothing_but_keeps_the_raw_file(
    engine: Engine, tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="unexpected history response shape"):
        fetch_and_load_window(
            engine,
            CODE,
            FROM,
            TO,
            today=PAST,
            now=T1,
            fetch=FakeFetch(b'{"oops": true}'),
            raw_dir=tmp_path,
        )

    assert query(engine, "SELECT count(*) FROM raw.nav_history")[0][0] == 0
    assert query(engine, "SELECT count(*) FROM raw.amfi_file")[0][0] == 0
    (saved,) = list((tmp_path / str(CODE)).glob("*.json"))  # evidence for debugging
    assert saved.read_bytes() == b'{"oops": true}'


def test_backfill_splits_windows_and_pauses_only_after_real_requests(
    engine: Engine, tmp_path: Path
) -> None:
    start = date(2025, 1, 1)
    end = start + timedelta(days=400)  # needs two windows
    today = end + timedelta(days=5)
    fetch = FakeFetch(body(), echo_url=True)  # an empty window is valid
    pauses: list[float] = []

    first = backfill_scheme(
        engine, CODE, start, end, today=today, fetch=fetch, sleep=pauses.append, raw_dir=tmp_path
    )
    assert [o.status for o in first] == ["loaded", "loaded"]
    assert len(fetch.urls) == 2
    assert len(pauses) == 2

    again = backfill_scheme(
        engine, CODE, start, end, today=today, fetch=fetch, sleep=pauses.append, raw_dir=tmp_path
    )
    assert [o.status for o in again] == ["cached", "cached"]
    assert len(fetch.urls) == 2  # no new network calls
    assert len(pauses) == 2  # and no new pauses


def test_one_failing_scheme_does_not_stop_the_others(engine: Engine, tmp_path: Path) -> None:
    entries = [
        WatchlistEntry(CODE, "Good Fund", "test"),
        WatchlistEntry(CODE + 1, "Broken Fund", "test"),
        WatchlistEntry(CODE + 2, "Another Good Fund", "test"),
    ]

    def fetch(url: str) -> bytes:
        if f"sd_id={CODE + 1}" in url:
            return b'{"oops": true}'  # a response whose shape we do not recognise
        # Like the real API, each response mentions its own request, so no two are identical.
        return FakeFetch(body(("2026-12-01", "10.5")), echo_url=True)(url)

    results = backfill_watchlist(
        engine,
        entries,
        FROM,
        TO,
        today=PAST,
        fetch=fetch,
        sleep=lambda _: None,
        raw_dir=tmp_path,
    )

    assert [r.error is None for r in results] == [True, False, True]
    assert results[1].error is not None
    assert "unexpected history response shape" in results[1].error
    loaded = query(engine, "SELECT DISTINCT scheme_code FROM raw.nav_history ORDER BY 1")
    assert [r.scheme_code for r in loaded] == [CODE, CODE + 2]
