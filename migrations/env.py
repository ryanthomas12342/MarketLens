"""Alembic runs this file to connect to the database and apply migrations."""

from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import create_engine

from marketlens.config import database_url
from marketlens.db import RAW, Base

if context.config.config_file_name is not None:
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)


def include_name(name: str | None, type_: str, parent_names: Any) -> bool:
    """Only compare our own schema; other schemas (dbt's, later) are not Alembic's business."""
    return name == RAW if type_ == "schema" else True


# Tests pass their own database URL in; otherwise use the one from .env.
url = context.config.attributes.get("url") or database_url()
engine = create_engine(url)

with engine.connect() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        include_schemas=True,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()

engine.dispose()
