"""Import a CAS PDF into Postgres: read it, check it, then store it, all or nothing.

    uv run python -m marketlens.ingestion.cas_load data/cas/statement.pdf

The PDF password is asked for at a hidden prompt and is never stored. Only counts are printed on
success. A refused statement prints its reasons (scheme names and last four folio characters, no
personal details). Checking rules are in marketlens.ingestion.cas; decisions in DECISIONS 018.
"""

import getpass
import hashlib
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path

import casparser
from casparser.exceptions import IncorrectPasswordError, ParserException
from casparser.types import CASData
from sqlalchemy import Engine, create_engine, insert
from sqlalchemy.dialects.postgresql import insert as pg_insert

from marketlens.config import cas_folio_key, database_url
from marketlens.db import CasImport, CasScheme, CasTransaction
from marketlens.ingestion.cas import CasRejectedError, CasStatement, statement_from_cas

BATCH_SIZE = 1000


@dataclass(frozen=True)
class CasLoadSummary:
    import_id: int | None  # None means this exact PDF was imported before
    schemes: int = 0
    transactions: int = 0


def read_pdf(path: Path, password: str) -> CASData:
    """Parse the PDF with casparser, which works entirely on this machine."""
    try:
        data = casparser.read_cas_pdf(path, password)
    except IncorrectPasswordError:
        raise CasRejectedError(["the PDF password is wrong"]) from None
    except ParserException as error:
        raise CasRejectedError([f"the PDF could not be read: {error}"]) from None
    if not isinstance(data, CASData):
        raise CasRejectedError(
            ["this is a demat (NSDL/CDSL) statement; it lists holdings but not mutual fund trades"]
        )
    return data


def load_statement(
    engine: Engine, statement: CasStatement, *, pdf_sha256: str, imported_at: datetime
) -> CasLoadSummary:
    """Store the import, its schemes and transactions. Everything commits, or nothing does."""
    with engine.begin() as connection:
        import_id = connection.execute(
            pg_insert(CasImport)
            .values(
                pdf_sha256=pdf_sha256,
                imported_at=imported_at,
                source=statement.source,
                period_from=statement.period_from,
                period_to=statement.period_to,
                scheme_count=len(statement.schemes),
                transaction_count=statement.transaction_count,
            )
            .on_conflict_do_nothing(index_elements=[CasImport.pdf_sha256])
            .returning(CasImport.id)
        ).scalar_one_or_none()
        if import_id is None:
            return CasLoadSummary(import_id=None)

        for scheme in statement.schemes:
            scheme_id = connection.execute(
                insert(CasScheme)
                .values(
                    import_id=import_id,
                    folio_hash=scheme.folio_hash,
                    folio_last4=scheme.folio_last4,
                    isin=scheme.isin,
                    amfi_code=scheme.amfi_code,
                    scheme_name=scheme.scheme_name,
                    open_units=scheme.open_units,
                    close_units=scheme.close_units,
                    valuation_date=scheme.valuation_date,
                    valuation_nav=scheme.valuation_nav,
                    valuation_value=scheme.valuation_value,
                )
                .returning(CasScheme.id)
            ).scalar_one()
            for batch in batched(scheme.transactions, BATCH_SIZE):
                connection.execute(
                    insert(CasTransaction),
                    [
                        {
                            "cas_scheme_id": scheme_id,
                            "row_number": t.row,
                            "tx_date": t.tx_date,
                            "tx_type": t.tx_type,
                            "amount": t.amount,
                            "units": t.units,
                            "nav": t.nav,
                            "nav_derived": t.nav_derived,
                            "balance": t.balance,
                        }
                        for t in batch
                    ],
                )
    return CasLoadSummary(import_id, len(statement.schemes), statement.transaction_count)


def run(arguments: list[str]) -> None:
    if len(arguments) != 1:
        raise SystemExit("usage: python -m marketlens.ingestion.cas_load PATH_TO_CAS.pdf")
    path = Path(arguments[0])
    if not path.is_file():
        raise SystemExit(f"no such file: {path}")
    password = getpass.getpass("PDF password (not shown, not saved): ")
    try:
        statement = statement_from_cas(read_pdf(path, password), cas_folio_key())
    except CasRejectedError as refused:
        print("REFUSED. Nothing was stored:")
        for reason in refused.reasons:
            print(f"  - {reason}")
        raise SystemExit(1) from None

    summary = load_statement(
        create_engine(database_url()),
        statement,
        pdf_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        imported_at=datetime.now(UTC).replace(microsecond=0),
    )
    if summary.import_id is None:
        print("This exact PDF was already imported. Nothing changed.")
        return
    print(
        f"Imported {summary.schemes} schemes and {summary.transactions} transactions, "
        f"statement period {statement.period_from} to {statement.period_to}. "
        "Every scheme's units reconcile to its closing balance."
    )


if __name__ == "__main__":
    run(sys.argv[1:])
