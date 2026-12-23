"""Add per-user AI daily usage quota ledger.

Revision ID: 0003_ai_usage
Revises: 0002_payment_events
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_ai_usage"
down_revision = "0002_payment_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_usage",
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("usage_date", sa.Text(), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "usage_date", name="pk_ai_usage"),
    )


def downgrade() -> None:
    op.drop_table("ai_usage")
