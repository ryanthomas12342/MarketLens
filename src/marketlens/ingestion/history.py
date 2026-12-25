"""NAV history for one scheme, from AMFI's own per-scheme API (the one its NAV history page uses).

python -m marketlens.ingestion.history CODE FROM TO     # dates as YYYY-MM-DD
python -m marketlens.ingestion.history watchlist        # every scheme in config/watchlist.csv

Rules we follow with this undocumented endpoint: one scheme at a time, a pause between requests,
windows of at most one year (the largest size we have tested), past windows fetched only once,
and the raw response saved unchanged before anything else happens.
"""

import csv
import hashlib
import json
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from itertools import batched
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import Engine, create_engine, func, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from marketlens.config import database_url
from marketlens.db import AmfiFile, AmfiRejectedRow, NavHistory
from marketlens.ingestion.amfi import MAX_DAYS_AHEAD, RejectedRow

HISTORY_URL = "https://www.amfiindia.com/api/nav-history"
RAW_DIR = Path("data/raw/amfi_history")
WATCHLIST = Path("config/watchlist.csv")
DEFAULT_START = date(2021, 12, 26)  # five 365-day windows end exactly on 2026-12-24
USER_AGENT = "MarketLens-learning-project/0.1"  # says what we are, without personal details
MAX_WINDOW_DAYS = 365  # tested: 19-Dec-2025 to 18-Dec-2026 returned 250 records in one request
PAUSE_SECONDS = 2.0
BATCH_SIZE = 1000
NAV_STEP = Decimal("0.000001")  # raw.nav_history.nav is NUMERIC(18, 6)


@dataclass(frozen=True)
class HistoricalNav:
    """One scheme's price on one date, as reported by the history API."""

    scheme_code: int
    nav_date: date
    nav: Decimal
    mf_name: str
    scheme_name: str
    plan: str | None
    option: str | None
    published_at: datetime | None


@dataclass(frozen=True)
class HistoryParseResult:
    records: list[HistoricalNav]
    rejected: list[RejectedRow]


# --- request ----------------------------------------------------------------------------------


def history_url(scheme_code: int, from_date: date, to_date: date) -> str:
    return (
        f"{HISTORY_URL}?query_type=historical_period"
        f"&from_date={from_date.isoformat()}&to_date={to_date.isoformat()}&sd_id={scheme_code}"
    )


def fetch_history(url: str) -> bytes:
    """One GET. Raises on a network error or a non-2xx status."""
    response = httpx.get(
        url, headers={"User-Agent": USER_AGENT}, timeout=60.0, follow_redirects=True
    )
    response.raise_for_status()
    return response.content


def windows(start: date, end: date) -> list[tuple[date, date]]:
    """Split start..end (both inclusive) into consecutive windows of at most MAX_WINDOW_DAYS."""
    if end < start:
        raise ValueError(f"end {end} is before start {start}")
    result = []
    cursor = start
    while cursor <= end:
        window_end = min(cursor + timedelta(days=MAX_WINDOW_DAYS - 1), end)
        result.append((cursor, window_end))
        cursor = window_end + timedelta(days=1)
    return result


def save_raw(
    content: bytes,
    scheme_code: int,
    from_date: date,
    to_date: date,
    fetched_at: datetime,
    raw_dir: Path = RAW_DIR,
) -> Path:
    """Store the response bytes unchanged. Never overwrites an existing file."""
    folder = raw_dir / str(scheme_code)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{from_date}_{to_date}_{fetched_at:%Y%m%dT%H%M%SZ}.json"
    with path.open("xb") as file:
        file.write(content)
    return path


# --- parse and validate -----------------------------------------------------------------------


def _reject_constant(name: str) -> Any:
    raise ValueError(f"JSON contains {name}")  # NaN and Infinity are not valid NAVs


def _optional(value: object) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def parse_history(
    content: bytes, *, scheme_code: int, from_date: date, to_date: date, today: date
) -> HistoryParseResult:
    """Validate a history response. A malformed document raises ValueError (fail loudly);
    a bad individual record is rejected with a reason and kept for inspection."""
    try:
        # parse_float=Decimal: numbers go straight to Decimal and never become binary floats.
        document = json.loads(
            content.decode("utf-8-sig"), parse_float=Decimal, parse_constant=_reject_constant
        )
        data = document["data"]
        mf_name = str(data["mf_name"])
        scheme_name = str(data["scheme_name"])
        groups = data["nav_groups"]
        if not isinstance(groups, list):
            raise TypeError("nav_groups is not a list")
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError(f"unexpected history response shape: {error!r}") from error

    records: list[HistoricalNav] = []
    rejected: list[RejectedRow] = []
    seen: set[date] = set()
    index = 0
    for group in groups:
        group_records = group.get("historical_records") if isinstance(group, dict) else None
        if not isinstance(group_records, list):
            raise ValueError("unexpected history response shape: a group has no record list")
        for raw in group_records:
            index += 1
            try:
                if not isinstance(raw, dict):
                    raise ValueError("record is not a JSON object")
                record = _parse_record(
                    raw,
                    scheme_code=scheme_code,
                    mf_name=mf_name,
                    scheme_name=scheme_name,
                    from_date=from_date,
                    to_date=to_date,
                    today=today,
                )
                if record.nav_date in seen:
                    raise ValueError("duplicate date in response")
            except ValueError as error:
                rejected.append(RejectedRow(index, json.dumps(raw, default=str), str(error)))
                continue
            seen.add(record.nav_date)
            records.append(record)
    return HistoryParseResult(records, rejected)


def _parse_record(
    raw: dict[str, Any],
    *,
    scheme_code: int,
    mf_name: str,
    scheme_name: str,
    from_date: date,
    to_date: date,
    today: date,
) -> HistoricalNav:
    if raw.get("repurchase") or raw.get("reissue"):
        raise ValueError("has repurchase/reissue prices, which we do not store yet")

    try:
        nav_date = date.fromisoformat(str(raw["date"]))
    except (KeyError, ValueError) as error:
        raise ValueError("date missing or not YYYY-MM-DD") from error
    if not from_date <= nav_date <= to_date:
        raise ValueError("date outside the requested window")
    if nav_date > today + MAX_DAYS_AHEAD:
        raise ValueError("date is in the future")

    value = raw.get("nav")
    if isinstance(value, bool) or not isinstance(value, Decimal | int):
        raise ValueError("NAV is missing or not a number")
    nav = Decimal(value)
    if nav <= 0:
        raise ValueError("NAV is zero or negative")
    try:
        if nav.quantize(NAV_STEP) != nav:
            raise ValueError("NAV has more than 6 decimal places and would be rounded")
    except InvalidOperation as error:
        raise ValueError("NAV is out of range") from error

    published_at = None
    if raw.get("upload_time"):
        try:
            published_at = datetime.fromisoformat(str(raw["upload_time"]))
        except ValueError as error:
            raise ValueError("upload_time is not an ISO timestamp") from error
        if published_at.tzinfo is None:
            published_at = published_at.replace(tzinfo=UTC)

    return HistoricalNav(
        scheme_code=scheme_code,
        nav_date=nav_date,
        nav=nav,
        mf_name=mf_name,
        scheme_name=scheme_name,
        plan=_optional(raw.get("Plan")),
        option=_optional(raw.get("Option")),
        published_at=published_at,
    )


# --- load -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class HistoryLoadSummary:
    file_id: int | None  # None means this exact response was already loaded
    nav_rows: int = 0
    rejected_rows: int = 0


def load_history(
    engine: Engine,
    result: HistoryParseResult,
    *,
    content: bytes,
    fetched_at: datetime,
    file_path: str,
    source_url: str,
) -> HistoryLoadSummary:
    """Write the fetch record, NAVs and rejects. Everything commits, or nothing does."""
    with engine.begin() as connection:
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
            return HistoryLoadSummary(file_id=None)

        # Same rule as the daily file: a row last written by a later fetch is not overwritten.
        newer_file_ids = list(
            connection.scalars(select(AmfiFile.id).where(AmfiFile.fetched_at > fetched_at))
        )
        for records in batched(result.records, BATCH_SIZE):
            statement = pg_insert(NavHistory).values(
                [{**asdict(record), "file_id": file_id} for record in records]
            )
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[NavHistory.scheme_code, NavHistory.nav_date],
                    set_={
                        column.name: statement.excluded[column.name]
                        for column in NavHistory.__table__.columns
                        if not column.primary_key
                    },
                    where=NavHistory.file_id.not_in(newer_file_ids),
                )
            )
        if result.rejected:
            connection.execute(
                insert(AmfiRejectedRow),
                [{**asdict(row), "file_id": file_id} for row in result.rejected],
            )
    return HistoryLoadSummary(file_id, len(result.records), len(result.rejected))


# --- one window, and many ---------------------------------------------------------------------


@dataclass(frozen=True)
class WindowOutcome:
    from_date: date
    to_date: date
    status: str  # "cached" (no network call), "loaded", or "unchanged" (same bytes as before)
    accepted: int = 0
    rejected: int = 0


def _already_fetched(engine: Engine, url: str) -> bool:
    with engine.connect() as connection:
        count = connection.execute(
            select(func.count()).select_from(AmfiFile).where(AmfiFile.source_url == url)
        ).scalar_one()
    return count > 0


def fetch_and_load_window(
    engine: Engine,
    scheme_code: int,
    from_date: date,
    to_date: date,
    *,
    today: date,
    now: datetime | None = None,
    fetch: Callable[[str], bytes] = fetch_history,
    raw_dir: Path = RAW_DIR,
) -> WindowOutcome:
    """Fetch one window and load it. A window that ended before today is final, so if we
    already fetched it we make no network call at all."""
    url = history_url(scheme_code, from_date, to_date)
    if to_date < today and _already_fetched(engine, url):
        return WindowOutcome(from_date, to_date, "cached")

    fetched_at = (now or datetime.now(UTC)).replace(microsecond=0)
    content = fetch(url)
    path = save_raw(content, scheme_code, from_date, to_date, fetched_at, raw_dir)
    # If the shape is unexpected this raises, and the raw file stays on disk as evidence.
    result = parse_history(
        content, scheme_code=scheme_code, from_date=from_date, to_date=to_date, today=today
    )
    summary = load_history(
        engine,
        result,
        content=content,
        fetched_at=fetched_at,
        file_path=path.as_posix(),
        source_url=url,
    )
    status = "unchanged" if summary.file_id is None else "loaded"
    return WindowOutcome(from_date, to_date, status, len(result.records), len(result.rejected))


def backfill_scheme(
    engine: Engine,
    scheme_code: int,
    start: date,
    end: date,
    *,
    today: date,
    fetch: Callable[[str], bytes] = fetch_history,
    sleep: Callable[[float], None] = time.sleep,
    raw_dir: Path = RAW_DIR,
) -> list[WindowOutcome]:
    """Fetch start..end in windows, pausing after every real network call."""
    outcomes = []
    for from_date, to_date in windows(start, end):
        outcome = fetch_and_load_window(
            engine, scheme_code, from_date, to_date, today=today, fetch=fetch, raw_dir=raw_dir
        )
        outcomes.append(outcome)
        if outcome.status != "cached":
            sleep(PAUSE_SECONDS)
    return outcomes


@dataclass(frozen=True)
class WatchlistEntry:
    scheme_code: int
    scheme_name: str
    reason: str


def read_watchlist(path: Path = WATCHLIST) -> list[WatchlistEntry]:
    """Read the watchlist CSV. A malformed file is an error, never a silent skip."""
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != ["scheme_code", "scheme_name", "reason"]:
            raise ValueError(f"{path}: header must be scheme_code,scheme_name,reason")
        entries = []
        for line_number, row in enumerate(reader, start=2):
            try:
                entries.append(
                    WatchlistEntry(int(row["scheme_code"]), row["scheme_name"], row["reason"])
                )
            except (ValueError, TypeError) as error:
                raise ValueError(f"{path} line {line_number}: bad scheme_code") from error
    codes = [entry.scheme_code for entry in entries]
    if len(codes) != len(set(codes)):
        raise ValueError(f"{path}: duplicate scheme_code")
    return entries


@dataclass(frozen=True)
class SchemeBackfill:
    entry: WatchlistEntry
    outcomes: list[WindowOutcome]
    error: str | None = None


def backfill_watchlist(
    engine: Engine,
    entries: list[WatchlistEntry],
    start: date,
    end: date,
    *,
    today: date,
    fetch: Callable[[str], bytes] = fetch_history,
    sleep: Callable[[float], None] = time.sleep,
    raw_dir: Path = RAW_DIR,
) -> list[SchemeBackfill]:
    """Backfill every scheme. One scheme failing is reported and the rest carry on; windows
    already loaded stay loaded, and a re-run resumes where it stopped."""
    results = []
    for entry in entries:
        try:
            outcomes = backfill_scheme(
                engine,
                entry.scheme_code,
                start,
                end,
                today=today,
                fetch=fetch,
                sleep=sleep,
                raw_dir=raw_dir,
            )
            results.append(SchemeBackfill(entry, outcomes))
        except (httpx.HTTPError, ValueError) as error:
            results.append(SchemeBackfill(entry, [], error=f"{type(error).__name__}: {error}"))
    return results


def _print_outcomes(outcomes: list[WindowOutcome]) -> None:
    for outcome in outcomes:
        print(
            f"  {outcome.from_date} .. {outcome.to_date}: {outcome.status}"
            f"  accepted={outcome.accepted} rejected={outcome.rejected}"
        )


def run(arguments: list[str]) -> None:
    engine = create_engine(database_url())
    today = datetime.now().astimezone().date()

    if arguments[:1] == ["watchlist"]:
        start = date.fromisoformat(arguments[1]) if len(arguments) > 1 else DEFAULT_START
        end = date.fromisoformat(arguments[2]) if len(arguments) > 2 else today - timedelta(days=1)
        failed = 0
        for result in backfill_watchlist(engine, read_watchlist(), start, end, today=today):
            print(f"{result.entry.scheme_code} {result.entry.scheme_name}")
            if result.error:
                failed += 1
                print(f"  FAILED: {result.error}")
            else:
                _print_outcomes(result.outcomes)
        if failed:
            raise SystemExit(f"{failed} scheme(s) failed; run again to resume")
        return

    if len(arguments) != 3:
        raise SystemExit(
            "usage: python -m marketlens.ingestion.history CODE FROM TO\n"
            "       python -m marketlens.ingestion.history watchlist [FROM TO]"
        )
    scheme_code = int(arguments[0])
    start, end = date.fromisoformat(arguments[1]), date.fromisoformat(arguments[2])
    _print_outcomes(backfill_scheme(engine, scheme_code, start, end, today=today))


if __name__ == "__main__":
    run(sys.argv[1:])
