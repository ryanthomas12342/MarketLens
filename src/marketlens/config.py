"""Settings, read from environment variables (and the git-ignored .env file)."""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def database_url(database: str | None = None) -> URL:
    """Build the connection URL. `database` overrides POSTGRES_DB (used by tests).

    A URL object hides the password when printed or logged.
    """
    load_dotenv(PROJECT_ROOT / ".env")  # variables already set in the environment win
    try:
        return URL.create(
            "postgresql+psycopg",
            username=os.environ["POSTGRES_USER"],
            password=os.environ["POSTGRES_PASSWORD"],
            # Inside Docker Compose the database is the service "postgres", not this machine.
            host=os.environ.get("POSTGRES_HOST", "127.0.0.1"),
            port=int(os.environ["POSTGRES_PORT"]),
            database=database or os.environ["POSTGRES_DB"],
        )
    except KeyError as missing:
        raise RuntimeError(f"Missing setting {missing}. Copy .env.example to .env.") from None


def cas_folio_key() -> bytes:
    """The secret used to hash folio numbers, so the database never holds one.

    Without the key a hash cannot be reversed by trying numbers; with it, you can check whether a
    given folio matches. Keep it in .env and do not change it: new hashes would not match old ones.
    """
    load_dotenv(PROJECT_ROOT / ".env")
    value = os.environ.get("CAS_FOLIO_KEY", "")
    if len(value) < 32:
        raise RuntimeError("Missing or short CAS_FOLIO_KEY (32+ characters). See .env.example.")
    return value.encode()
