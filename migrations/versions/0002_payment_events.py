"""Add payment webhook idempotency ledger.

Revision ID: 0002_payment_events
Revises: 0001_initial
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_payment_events"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payment_events",
        sa.Column("event_pk", sa.Text(), primary_key=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("provider_event_id", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("booking_id", sa.Text()),
        sa.Column("received_at", sa.Text(), nullable=False),
        sa.Column("payload_sha256", sa.Text(), nullable=False),
        sa.UniqueConstraint("provider", "provider_event_id", name="uq_payment_events_provider_event"),
    )
    op.create_index("ix_payment_events_booking_id", "payment_events", ["booking_id"])


def downgrade() -> None:
    op.drop_index("ix_payment_events_booking_id", table_name="payment_events")
    op.drop_table("payment_events")
