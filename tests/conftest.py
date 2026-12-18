"""Shared fixtures. Database tests use a separate database, never your real data."""

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError

from marketlens.config import PROJECT_ROOT, database_url

TEST_DATABASE = "marketlens_test"


@pytest.fixture
def engine() -> Iterator[Engine]:
    """A freshly migrated, empty test database. Skips the test if Postgres is not running."""
    try:
        admin = create_engine(database_url(), isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            exists = connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": TEST_DATABASE}
            )
            if not exists:
                connection.execute(text(f"CREATE DATABASE {TEST_DATABASE}"))
        admin.dispose()
    except (OperationalError, RuntimeError) as error:
        pytest.skip(f"Postgres is not available: {type(error).__name__}")

    url = database_url(TEST_DATABASE)
    test_engine = create_engine(url)
    with test_engine.begin() as connection:  # safe: this is only ever the test database
        connection.execute(text("DROP SCHEMA IF EXISTS raw CASCADE"))
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["url"] = url
    command.upgrade(config, "head")

    yield test_engine
    test_engine.dispose()
