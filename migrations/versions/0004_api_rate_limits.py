"""Add hashed API rate-limit buckets.

Revision ID: 0004_api_rate_limits
Revises: 0003_ai_usage
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_api_rate_limits"
down_revision = "0003_ai_usage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "api_rate_limits",
        sa.Column("rate_key", sa.Text(), nullable=False),
        sa.Column("window_start", sa.BigInteger(), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("rate_key", "window_start", name="pk_api_rate_limits"),
    )
    op.create_index("ix_api_rate_limits_window_start", "api_rate_limits", ["window_start"])


def downgrade() -> None:
    op.drop_index("ix_api_rate_limits_window_start", table_name="api_rate_limits")
    op.drop_table("api_rate_limits")
