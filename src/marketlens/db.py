"""Table definitions for the raw layer.

These classes describe the schema. The database itself is changed only by the migrations in
migrations/, and `alembic check` confirms the two still agree.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    MetaData,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

RAW = "raw"


class Base(DeclarativeBase):
    # Predictable constraint names, so later migrations can refer to them.
    metadata = MetaData(
        schema=RAW,
        naming_convention={
            "pk": "pk_%(table_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
        },
    )


class AmfiFile(Base):
    """One downloaded file: where every loaded row came from."""

    __tablename__ = "amfi_file"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_url: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    file_path: Mapped[str] = mapped_column(Text)
    accepted_count: Mapped[int]
    rejected_count: Mapped[int]


class Nav(Base):
    """One scheme's NAV on one date."""

    __tablename__ = "nav"
    __table_args__ = (CheckConstraint("nav > 0", name="nav_positive"),)

    scheme_code: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    nav_date: Mapped[date] = mapped_column(primary_key=True)
    nav: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    scheme_name: Mapped[str] = mapped_column(Text)
    isin_payout_or_growth: Mapped[str | None] = mapped_column(Text)
    isin_reinvestment: Mapped[str | None] = mapped_column(Text)
    plan: Mapped[str | None] = mapped_column(Text)
    option: Mapped[str | None] = mapped_column(Text)
    amc: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    file_id: Mapped[int] = mapped_column(ForeignKey(AmfiFile.id))


class NavHistory(Base):
    """One scheme's NAV on one date, from AMFI's per-scheme history API.

    A separate table from `nav` because that feed carries different fields (no category, no
    ISINs, but a publication time). Each raw table mirrors exactly what its source provides.
    """

    __tablename__ = "nav_history"
    __table_args__ = (CheckConstraint("nav > 0", name="nav_positive"),)

    scheme_code: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    nav_date: Mapped[date] = mapped_column(primary_key=True)
    nav: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    mf_name: Mapped[str] = mapped_column(Text)
    scheme_name: Mapped[str] = mapped_column(Text)
    plan: Mapped[str | None] = mapped_column(Text)
    option: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    file_id: Mapped[int] = mapped_column(ForeignKey(AmfiFile.id))


class AmfiRejectedRow(Base):
    """A row we refused, with the reason."""

    __tablename__ = "amfi_rejected_row"

    id: Mapped[int] = mapped_column(primary_key=True)
    file_id: Mapped[int] = mapped_column(ForeignKey(AmfiFile.id))
    line_number: Mapped[int]
    raw_line: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
