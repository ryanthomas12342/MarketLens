"""Integration tests: the loader against a real Postgres, with synthetic data."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, Row, text
from sqlalchemy.exc import IntegrityError

from marketlens.ingestion.amfi import EXPECTED_HEADER, ParseResult, parse_nav_file
from marketlens.ingestion.load import LoadSummary, load_nav_file

pytestmark = pytest.mark.integration

MONDAY = datetime(2026, 12, 14, 18, 0, tzinfo=UTC)
TUESDAY = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)


def make_file(first_nav: str) -> tuple[bytes, ParseResult]:
    content = "\n".join(
        [
            EXPECTED_HEADER,
            "Open Ended Schemes(Equity)",
            "Example Mutual Fund",
            f"100001;INF000000001;-;Fund A;Direct Plan;Growth;{first_nav};11-Dec-2026",
            "100002;INF000000002;-;Fund B;Direct Plan;Growth;20.0000;11-Dec-2026",
            "100003;INF000000003;-;Fund C;Direct Plan;Growth;0.0000;11-Dec-2026",
        ]
    )
    return content.encode(), parse_nav_file(content, today=date(2026, 12, 15))


def load(engine: Engine, first_nav: str, fetched_at: datetime) -> LoadSummary:
    content, result = make_file(first_nav)
    return load_nav_file(
        engine, result, content=content, fetched_at=fetched_at, file_path="synthetic.txt"
    )


def query(engine: Engine, sql: str) -> list[Row[Any]]:
    with engine.connect() as connection:
        return list(connection.execute(text(sql)))


def counts(engine: Engine) -> tuple[int, ...]:
    return tuple(
        query(engine, f"SELECT count(*) FROM raw.{table}")[0][0]  # noqa: S608 - fixed names
        for table in ("amfi_file", "nav", "amfi_rejected_row")
    )


def first_nav(engine: Engine) -> Decimal:
    value: Decimal = query(engine, "SELECT nav FROM raw.nav WHERE scheme_code = 100001")[0][0]
    return value


def test_loads_navs_and_rejects_with_provenance(engine: Engine) -> None:
    summary = load(engine, "10.5000", MONDAY)

    assert counts(engine) == (1, 2, 1)
    assert first_nav(engine) == Decimal("10.5")
    assert {row.file_id for row in query(engine, "SELECT file_id FROM raw.nav")} == {
        summary.file_id
    }
    [rejected] = query(engine, "SELECT reason FROM raw.amfi_rejected_row")
    assert rejected.reason == "NAV is zero or negative"


def test_loading_the_same_file_twice_changes_nothing(engine: Engine) -> None:
    load(engine, "10.5000", MONDAY)
    second = load(engine, "10.5000", TUESDAY)

    assert second.file_id is None
    assert counts(engine) == (1, 2, 1)


def test_newer_file_corrects_a_nav_without_adding_rows(engine: Engine) -> None:
    load(engine, "10.5000", MONDAY)
    load(engine, "10.7500", TUESDAY)

    assert first_nav(engine) == Decimal("10.75")
    assert counts(engine) == (2, 2, 2)


def test_older_file_cannot_overwrite_a_newer_value(engine: Engine) -> None:
    load(engine, "10.7500", TUESDAY)
    load(engine, "10.5000", MONDAY)

    assert first_nav(engine) == Decimal("10.75")


def test_failed_load_leaves_nothing_behind(engine: Engine) -> None:
    content, result = make_file("10.5000")
    # Bypass the parser to force a row that breaks the database's own nav > 0 check.
    broken = replace(result, records=[replace(result.records[0], nav=Decimal("-1"))])

    with pytest.raises(IntegrityError):
        load_nav_file(engine, broken, content=content, fetched_at=MONDAY, file_path="synthetic.txt")

    assert counts(engine) == (0, 0, 0)  # the amfi_file row was rolled back too
