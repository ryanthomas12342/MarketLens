"""Load a parsed AMFI file into Postgres, all in one transaction.

python -m marketlens.ingestion.load            # download today's file, then load it
python -m marketlens.ingestion.load PATH       # load a file saved earlier
"""

import hashlib
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path

from sqlalchemy import Engine, create_engine, func, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from marketlens.config import database_url
from marketlens.db import AmfiFile, AmfiRejectedRow, Nav
from marketlens.ingestion.amfi import (
    AMFI_NAV_URL,
    ParseResult,
    download_nav_file,
    parse_nav_file,
    save_raw,
)

BATCH_SIZE = 1000  # rows per statement: far fewer round trips than one insert per row


@dataclass(frozen=True)
class LoadSummary:
    file_id: int | None  # None means this exact file was already loaded
    nav_rows: int = 0
    rejected_rows: int = 0


def load_nav_file(
    engine: Engine,
    result: ParseResult,
    *,
    content: bytes,
    fetched_at: datetime,
    file_path: str,
    source_url: str = AMFI_NAV_URL,
) -> LoadSummary:
    """Write the file record, NAVs and rejects. Everything commits, or nothing does."""
    with engine.begin() as connection:  # commits on success, rolls back on any exception
        file_id = connection.execute(
            pg_insert(AmfiFile)
            .values(
                source_url=source_url,
                fetched_at=fetched_at,
                sha256=hashlib.sha256(content).hexdigest(),
                file_path=file_path,
                accepted_count=len(result.records),
                rejected_count=len(result.rejected),
            )
            .on_conflict_do_nothing(index_elements=[AmfiFile.sha256])
            .returning(AmfiFile.id)
        ).scalar_one_or_none()
        if file_id is None:
            return LoadSummary(file_id=None)

        # Rows last written by a file fetched *after* this one must not be overwritten.
        # Fetched as a separate query: a subquery inside ON CONFLICT loses the schema name.
        newer_file_ids = list(
            connection.scalars(select(AmfiFile.id).where(AmfiFile.fetched_at > fetched_at))
        )

        for records in batched(result.records, BATCH_SIZE):
            statement = pg_insert(Nav).values(
                [{**asdict(record), "file_id": file_id} for record in records]
            )
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[Nav.scheme_code, Nav.nav_date],
                    set_={
                        column.name: statement.excluded[column.name]
                        for column in Nav.__table__.columns
                        if not column.primary_key
                    },
                    where=Nav.file_id.not_in(newer_file_ids),
                )
            )

        if result.rejected:
            connection.execute(
                insert(AmfiRejectedRow),
                [{**asdict(row), "file_id": file_id} for row in result.rejected],
            )

    return LoadSummary(file_id, len(result.records), len(result.rejected))


def _fetched_at_from_name(path: Path) -> datetime:
    """Saved files are named NAVAll_<UTC time>.txt, so the fetch time is not lost."""
    return datetime.strptime(path.stem, "NAVAll_%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


def run(arguments: list[str]) -> None:
    if arguments:
        path = Path(arguments[0])
        content = path.read_bytes()
        fetched_at = _fetched_at_from_name(path)
    else:
        fetched_at = datetime.now(UTC).replace(microsecond=0)
        content = download_nav_file()
        path = save_raw(content, fetched_at)

    # "Today" is the local date on which the file was fetched, so a replay parses the same way.
    result = parse_nav_file(content.decode("utf-8-sig"), today=fetched_at.astimezone().date())

    engine = create_engine(database_url())
    summary = load_nav_file(
        engine, result, content=content, fetched_at=fetched_at, file_path=path.as_posix()
    )
    with engine.connect() as connection:
        total = connection.execute(select(func.count()).select_from(Nav)).scalar_one()

    print(f"File:     {path}")
    if summary.file_id is None:
        print("This exact file is already loaded. Nothing changed.")
    else:
        print(f"Loaded as file_id {summary.file_id}")
        print(f"  NAV rows sent:     {summary.nav_rows:,}")
        print(f"  rejected recorded: {summary.rejected_rows:,}")
    print(f"raw.nav now holds {total:,} rows")


if __name__ == "__main__":
    run(sys.argv[1:])
