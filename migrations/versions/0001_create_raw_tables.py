"""Create the raw schema and its three tables.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS raw")

    op.create_table(
        "amfi_file",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("accepted_count", sa.Integer(), nullable=False),
        sa.Column("rejected_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("sha256", name="uq_amfi_file_sha256"),
        schema="raw",
    )

    op.create_table(
        "nav",
        sa.Column("scheme_code", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("nav_date", sa.Date(), primary_key=True),
        sa.Column("nav", sa.Numeric(18, 6), nullable=False),
        sa.Column("scheme_name", sa.Text(), nullable=False),
        sa.Column("isin_payout_or_growth", sa.Text()),
        sa.Column("isin_reinvestment", sa.Text()),
        sa.Column("plan", sa.Text()),
        sa.Column("option", sa.Text()),
        sa.Column("amc", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("file_id", sa.Integer(), nullable=False),
        sa.CheckConstraint("nav > 0", name=op.f("ck_nav_nav_positive")),
        sa.ForeignKeyConstraint(["file_id"], ["raw.amfi_file.id"], name="fk_nav_file_id"),
        schema="raw",
    )

    op.create_table(
        "amfi_rejected_row",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("file_id", sa.Integer(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("raw_line", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["file_id"], ["raw.amfi_file.id"], name="fk_amfi_rejected_row_file_id"
        ),
        schema="raw",
    )


def downgrade() -> None:
    op.drop_table("amfi_rejected_row", schema="raw")
    op.drop_table("nav", schema="raw")
    op.drop_table("amfi_file", schema="raw")
    op.execute("DROP SCHEMA raw")
