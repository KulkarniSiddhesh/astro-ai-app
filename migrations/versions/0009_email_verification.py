"""Add email ownership verification state and token storage.

Revision ID: 0009_email_verification
Revises: 0008_password_reset_tokens
"""
from alembic import op
import sqlalchemy as sa

revision = "0009_email_verification"
down_revision = "0008_password_reset_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email_verified_at", sa.Text(), nullable=True))
    # Existing accounts predate verification. Preserve access during rollout;
    # only accounts registered after this migration need to verify ownership.
    op.execute("UPDATE users SET email_verified_at = CURRENT_TIMESTAMP WHERE email_verified_at IS NULL")
    op.create_table(
        "email_verification_tokens",
        sa.Column("token_hash", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.Text(), nullable=False),
        sa.Column("consumed_at", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_email_verification_tokens_user_active",
        "email_verification_tokens",
        ["user_id", "consumed_at", "expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_email_verification_tokens_user_active", table_name="email_verification_tokens")
    op.drop_table("email_verification_tokens")
    op.drop_column("users", "email_verified_at")
