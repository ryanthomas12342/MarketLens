"""Integration tests: the returns service against a real Postgres, with synthetic marts."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import Engine, text

from marketlens.analytics.returns import Status
from marketlens.services.returns import (
    ReturnsUnavailableError,
    format_percent,
    format_report,
    run,
    scheme_returns,
)

GROWTH, IDCW, UNKNOWN = 100001, 100002, 100003


@pytest.fixture
def marts(engine: Engine) -> Engine:
    """The dbt tables the service reads, with only the columns it uses.

    dbt builds the real ones; `engine` always points at the test database.
    """
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS marts CASCADE"))
        connection.execute(text("CREATE SCHEMA marts"))
        connection.execute(
            text("""
            CREATE TABLE marts.dim_scheme (
                scheme_code integer, scheme_name text, plan_type text, option_class text,
                option_raw text, category_clean text, is_recently_priced boolean)
            """)
        )
        connection.execute(
            text("""
            CREATE TABLE marts.fct_nav_daily (
                scheme_code integer, nav_date date, nav numeric(18, 6), source text)
            """)
        )
        connection.execute(
            text("""
            INSERT INTO marts.dim_scheme VALUES
                (100001, 'Example Fund', 'Direct', 'Growth', 'Growth', 'Example Category', true),
                (100002, 'Example Fund', 'Direct', 'IDCW', 'IDCW Option', 'Example Category', true),
                (100003, 'Example Fund', 'Unknown', 'Unknown', NULL, 'Example Category', true)
            """)
        )
        # Inserted out of date order on purpose: the service must sort.
        connection.execute(
            text("""
            INSERT INTO marts.fct_nav_daily VALUES
                (100001, '2026-12-24', 121, 'daily_file'),
                (100001, '2024-12-24', 100, 'history_api'),
                (100001, '2025-12-24', 110, 'history_api'),
                (100002, '2025-12-24', 20, 'history_api'),
                (100002, '2026-12-24', 22, 'daily_file'),
                (100003, '2026-12-24', 10, 'daily_file')
            """)
        )
        connection.execute(text("DROP SCHEMA IF EXISTS staging CASCADE"))
        connection.execute(text("CREATE SCHEMA staging"))
        connection.execute(
            text("""
            CREATE TABLE staging.stg_history_fetch (
                scheme_code integer, from_date date, to_date date, fetched_on date,
                rejected_count integer)
            """)
        )
    return engine


@pytest.mark.parametrize(
    ("value", "expected"),
    [("0.14466", "14.47%"), ("-0.00004", "0.00%"), ("-0.00005", "-0.01%"), ("1.5", "150.00%")],
)
def test_format_percent(value: str, expected: str) -> None:
    assert format_percent(Decimal(value)) == expected


@pytest.mark.integration
def test_returns_carry_their_inputs_and_sources(marts: Engine) -> None:
    result = scheme_returns(marts, GROWTH)
    by_label = {item.period.label: item for item in result.returns}

    assert result.as_of == date(2026, 12, 24)
    assert by_label["1Y"].value == Decimal("0.1")  # 110 -> 121 in 365 days
    assert by_label["1M"].status is Status.NO_NAV_NEAR_START
    assert by_label["3Y"].status is Status.INSUFFICIENT_HISTORY
    assert result.nav_sources == {
        date(2025, 12, 24): "history_api",
        date(2026, 12, 24): "daily_file",
    }


@pytest.mark.integration
def test_report_shows_the_number_and_the_reason_for_a_missing_one(marts: Engine) -> None:
    report = format_report(scheme_returns(marts, GROWTH))
    assert "As of 2026-12-24: NAV 121.000000 (daily_file)" in report
    assert "10.00%  CAGR      asked for 2025-12-24 Wed, used 2025-12-24 Wed: " in report
    assert "NAV 110.000000 (history_api), 365 days" in report
    assert "insufficient history (asked for 2023-12-24 Sun)" in report


@pytest.mark.integration
@pytest.mark.parametrize("code", [IDCW, UNKNOWN])
def test_only_the_growth_option_gets_returns(marts: Engine, code: int) -> None:
    with pytest.raises(ReturnsUnavailableError, match="only right for the Growth option"):
        scheme_returns(marts, code)


@pytest.mark.integration
def test_unknown_scheme_is_refused(marts: Engine) -> None:
    with pytest.raises(ReturnsUnavailableError, match="not in our data"):
        scheme_returns(marts, 999999)


@pytest.mark.integration
def test_a_possibly_missed_nav_is_flagged_until_amfi_has_been_asked(marts: Engine) -> None:
    # The 1Y target, Wed 2025-12-24, has no NAV; Tuesday's is used.
    with marts.begin() as connection:
        connection.execute(
            text("""
            UPDATE marts.fct_nav_daily SET nav_date = '2025-12-23' WHERE nav_date = '2025-12-24'
            """)
        )
    report = format_report(scheme_returns(marts, GROWTH))
    assert "asked for 2025-12-24 Wed, used 2025-12-23 Tue" in report
    assert "CHECK: no NAV held for 2025-12-24 Wed." in report
    assert "marketlens.ingestion.history 100001 2025-12-23 2026-12-24" in report

    # A request for another scheme settles nothing; one for this scheme does.
    insert = text("""
        INSERT INTO staging.stg_history_fetch
        VALUES (:code, '2025-12-23', '2026-12-24', '2026-12-28', 0)
    """)
    with marts.begin() as connection:
        connection.execute(insert, {"code": IDCW})
    assert "CHECK" in format_report(scheme_returns(marts, GROWTH))
    with marts.begin() as connection:
        connection.execute(insert, {"code": GROWTH})
    assert "CHECK" not in format_report(scheme_returns(marts, GROWTH))


@pytest.mark.integration
def test_a_mistyped_code_does_not_stop_the_others(
    marts: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("marketlens.services.returns.create_engine", lambda url: marts)
    monkeypatch.setattr("marketlens.services.returns.database_url", lambda: "unused")
    with pytest.raises(SystemExit, match=r"1 scheme\(s\) refused"):
        run(["abc", str(GROWTH)])
    output = capsys.readouterr().out
    assert "REFUSED: 'abc' is not a scheme code" in output
    assert "100001  Example Fund" in output
