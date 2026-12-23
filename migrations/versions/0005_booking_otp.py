"""Store booking verification OTPs as hashes with explicit expiry.

Revision ID: 0005_booking_otp
Revises: 0004_api_rate_limits
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_booking_otp"
down_revision = "0004_api_rate_limits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bookings", sa.Column("otp_hash", sa.Text(), nullable=True))
    op.add_column("bookings", sa.Column("otp_expires_at", sa.Text(), nullable=True))
    op.add_column("bookings", sa.Column("otp_verified_at", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("bookings", "otp_verified_at")
    op.drop_column("bookings", "otp_expires_at")
    op.drop_column("bookings", "otp_hash")
