"""Create the CAS import tables: an import, its schemes, and their transactions.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cas_import",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("pdf_sha256", sa.String(64), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("period_from", sa.Date(), nullable=False),
        sa.Column("period_to", sa.Date(), nullable=False),
        sa.Column("scheme_count", sa.Integer(), nullable=False),
        sa.Column("transaction_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("pdf_sha256", name="uq_cas_import_pdf_sha256"),
        schema="raw",
    )
    op.create_table(
        "cas_scheme",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("import_id", sa.Integer(), nullable=False),
        sa.Column("folio_hash", sa.String(64), nullable=False),
        sa.Column("folio_last4", sa.String(4), nullable=False),
        sa.Column("isin", sa.Text()),
        sa.Column("amfi_code", sa.Text()),
        sa.Column("scheme_name", sa.Text(), nullable=False),
        sa.Column("open_units", sa.Numeric(18, 4), nullable=False),
        sa.Column("close_units", sa.Numeric(18, 4), nullable=False),
        sa.Column("valuation_date", sa.Date(), nullable=False),
        sa.Column("valuation_nav", sa.Numeric(18, 6), nullable=False),
        sa.Column("valuation_value", sa.Numeric(18, 2), nullable=False),
        sa.ForeignKeyConstraint(
            ["import_id"], ["raw.cas_import.id"], name="fk_cas_scheme_import_id"
        ),
        schema="raw",
    )
    op.create_table(
        "cas_transaction",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cas_scheme_id", sa.Integer(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("tx_date", sa.Date(), nullable=False),
        sa.Column("tx_type", sa.Text(), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("units", sa.Numeric(18, 4)),
        sa.Column("nav", sa.Numeric(18, 6)),
        sa.Column("nav_derived", sa.Boolean(), nullable=False),
        sa.Column("balance", sa.Numeric(18, 4)),
        sa.ForeignKeyConstraint(
            ["cas_scheme_id"], ["raw.cas_scheme.id"], name="fk_cas_transaction_cas_scheme_id"
        ),
        schema="raw",
    )


def downgrade() -> None:
    op.drop_table("cas_transaction", schema="raw")
    op.drop_table("cas_scheme", schema="raw")
    op.drop_table("cas_import", schema="raw")
