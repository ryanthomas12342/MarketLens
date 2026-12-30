"""CAS loading against a real Postgres (the test database), with made-up statements."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import Engine, text

from cas_samples import KEY, statement
from marketlens.ingestion.cas import statement_from_cas
from marketlens.ingestion.cas_load import CasLoadSummary, load_statement

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)


def counts(engine: Engine) -> tuple[int, int, int]:
    with engine.connect() as connection:
        imports = connection.scalar(text("SELECT count(*) FROM raw.cas_import")) or 0
        schemes = connection.scalar(text("SELECT count(*) FROM raw.cas_scheme")) or 0
        transactions = connection.scalar(text("SELECT count(*) FROM raw.cas_transaction")) or 0
    return imports, schemes, transactions


@pytest.mark.integration
def test_a_statement_is_stored_exactly_as_read(engine: Engine) -> None:
    result = load_statement(
        engine, statement_from_cas(statement(), KEY), pdf_sha256="a" * 64, imported_at=NOW
    )

    assert (result.schemes, result.transactions) == (1, 3)
    assert counts(engine) == (1, 1, 3)
    with engine.connect() as connection:
        scheme = connection.execute(text("SELECT * FROM raw.cas_scheme")).one()
        rows = connection.execute(
            text("SELECT tx_type, amount, units FROM raw.cas_transaction ORDER BY row_number")
        ).all()
    assert (scheme.isin, scheme.folio_last4, scheme.close_units) == (
        "INF000A00000",
        "0123",
        Decimal("49.9950"),
    )
    assert len(scheme.folio_hash) == 64
    assert [(r.tx_type, r.amount, r.units) for r in rows] == [
        ("PURCHASE_SIP", Decimal("5000.00"), Decimal("99.9950")),
        ("STAMP_DUTY_TAX", Decimal("0.25"), None),
        ("REDEMPTION", Decimal("3000.00"), Decimal("-50.0000")),
    ]


@pytest.mark.integration
def test_importing_the_same_pdf_twice_changes_nothing(engine: Engine) -> None:
    parsed = statement_from_cas(statement(), KEY)
    first = load_statement(engine, parsed, pdf_sha256="a" * 64, imported_at=NOW)
    second = load_statement(engine, parsed, pdf_sha256="a" * 64, imported_at=NOW)

    assert first.import_id is not None and second == CasLoadSummary(import_id=None)
    assert counts(engine) == (1, 1, 3)


@pytest.mark.integration
def test_no_personal_detail_reaches_the_database(engine: Engine) -> None:
    load_statement(
        engine, statement_from_cas(statement(), KEY), pdf_sha256="a" * 64, imported_at=NOW
    )
    with engine.connect() as connection:
        everything = " ".join(
            str(value)
            for query in (
                "SELECT * FROM raw.cas_import",
                "SELECT * FROM raw.cas_scheme",
                "SELECT * FROM raw.cas_transaction",
            )
            for row in connection.execute(text(query))
            for value in row
        )
    for personal in ("Test Person", "example.test", "1 Test Road", "9000000000", "AAAAA0000A",
                     "9990001", "made-up description"):  # fmt: skip
        assert personal not in everything


@pytest.mark.integration
def test_a_failure_part_way_stores_nothing(engine: Engine) -> None:
    broken = statement_from_cas(statement(), KEY)
    object.__setattr__(broken.schemes[0].transactions[1], "amount", None)  # NOT NULL column

    with pytest.raises(Exception, match="amount"):
        load_statement(engine, broken, pdf_sha256="b" * 64, imported_at=NOW)
    assert counts(engine) == (0, 0, 0)
