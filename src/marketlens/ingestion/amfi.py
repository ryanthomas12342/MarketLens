"""Daily NAVs from AMFI (Association of Mutual Funds in India).

The file is semicolon-separated text, but not a clean table. Heading lines are mixed in
with data rows:

    Scheme Code;ISIN ...;Net Asset Value;Date        <- header (once)
    Open Ended Schemes(Debt Scheme - ...)            <- category heading
    HDFC Mutual Fund                                 <- AMC heading
    128628;INF179KA1JC4;-;HDFC ...;24.4332;10-Dec-2026   <- data row

So the parser reads top to bottom and remembers the most recent headings. An AMC heading is
not always repeated after a new category heading, so the AMC carries over.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

AMFI_NAV_URL = "https://portal.amfiindia.com/spages/NAVAll.txt"
RAW_DIR = Path("data/raw/amfi")

EXPECTED_HEADER = (
    "Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;"
    "Scheme Name;Plan;Option;Net Asset Value;Date"
)
FIELD_COUNT = 8
STALE_AFTER = timedelta(days=7)

# Liquid and overnight funds earn interest every calendar day, so AMFI carries NAVs dated on
# coming weekends and holidays. The 4-day window is our own assumption (weekend + holidays).
DAILY_ACCRUAL_CATEGORIES = ("Liquid Fund", "Overnight Fund")
MAX_DAYS_AHEAD = timedelta(days=4)


@dataclass(frozen=True)
class SchemeNav:
    """One scheme's price on one date."""

    scheme_code: int
    isin_payout_or_growth: str | None
    isin_reinvestment: str | None
    scheme_name: str
    plan: str | None
    option: str | None
    nav: Decimal
    nav_date: date
    amc: str
    category: str


@dataclass(frozen=True)
class RejectedRow:
    """A data row we refused to accept, kept so that nothing disappears silently."""

    line_number: int
    raw_line: str
    reason: str


@dataclass(frozen=True)
class ParseResult:
    records: list[SchemeNav]
    rejected: list[RejectedRow]


def download_nav_file(url: str = AMFI_NAV_URL) -> bytes:
    """Download the file. Raises an exception on a network error or non-2xx status."""
    response = httpx.get(url, timeout=60.0, follow_redirects=True)
    response.raise_for_status()
    return response.content


def save_raw(content: bytes, fetched_at: datetime, raw_dir: Path = RAW_DIR) -> Path:
    """Store the downloaded bytes unchanged. Never overwrites an existing file."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / f"NAVAll_{fetched_at:%Y%m%dT%H%M%SZ}.txt"
    with path.open("xb") as file:  # "x" = fail if the file already exists
        file.write(content)
    return path


def parse_nav_file(text: str, today: date) -> ParseResult:
    """Turn the file's text into validated records plus a list of rejected rows.

    `today` is passed in, not read from the clock, so tests give the same result every day.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != EXPECTED_HEADER:
        found = lines[0] if lines else "<empty file>"
        raise ValueError(f"Unexpected AMFI header, the format may have changed: {found!r}")

    records: list[SchemeNav] = []
    rejected: list[RejectedRow] = []
    seen: set[tuple[int, date]] = set()
    category: str | None = None
    amc: str | None = None

    for line_number, line in enumerate(lines[1:], start=2):
        stripped = line.strip()
        if not stripped:
            continue

        if ";" not in stripped:  # a heading line
            if "Schemes(" in stripped:
                category = stripped  # the AMC may carry over
            else:
                amc = stripped
            continue

        try:
            record = _parse_row(stripped, amc=amc, category=category, today=today)
            key = (record.scheme_code, record.nav_date)
            if key in seen:
                raise ValueError("duplicate scheme code and date")
        except ValueError as error:
            rejected.append(RejectedRow(line_number, stripped, str(error)))
            continue

        seen.add(key)
        records.append(record)

    return ParseResult(records, rejected)


def _parse_row(line: str, *, amc: str | None, category: str | None, today: date) -> SchemeNav:
    """Parse one data row. Raises ValueError with a readable reason if it is invalid."""
    fields = [field.strip() for field in line.split(";")]
    if len(fields) != FIELD_COUNT:
        raise ValueError(f"expected {FIELD_COUNT} fields, found {len(fields)}")
    code, isin_growth, isin_reinvest, name, plan, option, nav_text, date_text = fields

    if amc is None or category is None:
        raise ValueError("row appears before its AMC or category heading")
    if not code.isdigit():
        raise ValueError("scheme code is not a number")
    if not name:
        raise ValueError("scheme name is empty")

    try:
        nav = Decimal(nav_text)  # built from the text, so no float rounding
    except InvalidOperation:
        raise ValueError("NAV is not a number") from None
    if not nav.is_finite():
        raise ValueError("NAV is not a number")
    if nav <= 0:
        raise ValueError("NAV is zero or negative")

    try:
        nav_date = datetime.strptime(date_text, "%d-%b-%Y").date()
    except ValueError:
        raise ValueError("date is not in DD-Mon-YYYY format") from None
    accrues_daily = any(name_part in category for name_part in DAILY_ACCRUAL_CATEGORIES)
    latest_allowed = today + MAX_DAYS_AHEAD if accrues_daily else today
    if nav_date > latest_allowed:
        raise ValueError("date is in the future")

    return SchemeNav(
        scheme_code=int(code),
        isin_payout_or_growth=_optional(isin_growth),
        isin_reinvestment=_optional(isin_reinvest),
        scheme_name=name,
        plan=_optional(plan),
        option=_optional(option),
        nav=nav,
        nav_date=nav_date,
        amc=amc,
        category=category,
    )


def _optional(value: str) -> str | None:
    """AMFI writes missing values as an empty string or '-'."""
    return None if value in ("", "-") else value


def run() -> None:
    """Download, save, parse and print a summary."""
    fetched_at = datetime.now(UTC)
    content = download_nav_file()
    path = save_raw(content, fetched_at)

    today = date.today()
    result = parse_nav_file(content.decode("utf-8-sig"), today=today)
    stale = sum(today - record.nav_date > STALE_AFTER for record in result.records)

    print(f"Source:   {AMFI_NAV_URL}")
    print(f"Saved:    {path} ({len(content):,} bytes)")
    print(f"Accepted: {len(result.records):,}")
    print(f"  of which older than {STALE_AFTER.days} days: {stale:,}")
    print(f"Rejected: {len(result.rejected):,}")
    for reason, count in Counter(row.reason for row in result.rejected).most_common():
        print(f"  {count:,} x {reason}")


if __name__ == "__main__":
    run()
