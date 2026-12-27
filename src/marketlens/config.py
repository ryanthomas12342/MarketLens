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
