"""Table definitions for the raw layer.

These classes describe the schema. The database itself is changed only by the migrations in
migrations/, and `alembic check` confirms the two still agree.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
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


class CasImport(Base):
    """One CAS statement we accepted. It holds no personal details, only what the statement says."""

    __tablename__ = "cas_import"

    id: Mapped[int] = mapped_column(primary_key=True)
    pdf_sha256: Mapped[str] = mapped_column(String(64), unique=True)  # of the PDF file's bytes
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(Text)  # CAMS or KFINTECH
    period_from: Mapped[date] = mapped_column(Date)
    period_to: Mapped[date] = mapped_column(Date)
    scheme_count: Mapped[int]
    transaction_count: Mapped[int]


class CasScheme(Base):
    """One scheme in one folio, from one import. The folio is stored as a keyed hash + last 4."""

    __tablename__ = "cas_scheme"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey(CasImport.id))
    folio_hash: Mapped[str] = mapped_column(String(64))
    folio_last4: Mapped[str] = mapped_column(String(4))
    isin: Mapped[str | None] = mapped_column(Text)
    amfi_code: Mapped[str | None] = mapped_column(Text)
    scheme_name: Mapped[str] = mapped_column(Text)
    open_units: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    close_units: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    valuation_date: Mapped[date] = mapped_column(Date)
    valuation_nav: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    valuation_value: Mapped[Decimal] = mapped_column(Numeric(18, 2))


class CasTransaction(Base):
    """One row of a scheme's statement. Amount and units are signed as the statement prints them."""

    __tablename__ = "cas_transaction"

    id: Mapped[int] = mapped_column(primary_key=True)
    cas_scheme_id: Mapped[int] = mapped_column(ForeignKey(CasScheme.id))
    row_number: Mapped[int]
    tx_date: Mapped[date] = mapped_column(Date)
    tx_type: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    units: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    nav: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    nav_derived: Mapped[bool] = mapped_column(Boolean)
    balance: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
