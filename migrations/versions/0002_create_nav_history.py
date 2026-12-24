"""Add raw.nav_history for NAVs from AMFI's per-scheme history API.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nav_history",
        sa.Column("scheme_code", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("nav_date", sa.Date(), primary_key=True),
        sa.Column("nav", sa.Numeric(18, 6), nullable=False),
        sa.Column("mf_name", sa.Text(), nullable=False),
        sa.Column("scheme_name", sa.Text(), nullable=False),
        sa.Column("plan", sa.Text()),
        sa.Column("option", sa.Text()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("file_id", sa.Integer(), nullable=False),
        sa.CheckConstraint("nav > 0", name=op.f("ck_nav_history_nav_positive")),
        sa.ForeignKeyConstraint(["file_id"], ["raw.amfi_file.id"], name="fk_nav_history_file_id"),
        schema="raw",
    )


def downgrade() -> None:
    op.drop_table("nav_history", schema="raw")
