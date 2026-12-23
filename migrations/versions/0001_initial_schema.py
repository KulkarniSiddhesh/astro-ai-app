"""Create initial AstroAI schema.

Revision ID: 0001_initial
Revises:
"""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("user_id", sa.Text(), primary_key=True),
        sa.Column("email", sa.Text(), nullable=False, unique=True),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("preferred_currency", sa.Text(), nullable=False, server_default="USD"),
        sa.Column("preferred_timezone", sa.Text(), nullable=False, server_default="UTC"),
        sa.Column("preferred_language", sa.Text(), nullable=False, server_default="English"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("role IN ('seeker', 'guruji', 'admin')", name="ck_users_role"),
    )
    op.create_table(
        "birth_profiles",
        sa.Column("profile_id", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("encrypted_pii", sa.Text(), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("tradition", sa.Text(), nullable=False, server_default="vedic"),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_table(
        "pujas",
        sa.Column("puja_id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("base_price_usd", sa.Float(), nullable=False),
        sa.Column("samagri_kit_usd", sa.Float(), nullable=False),
        sa.Column("supported_modes_json", sa.Text(), nullable=False),
        sa.Column("temple_options_json", sa.Text(), nullable=False),
        sa.Column("active", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_table(
        "gurujis",
        sa.Column("guruji_id", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("phone", sa.Text(), nullable=False),
        sa.Column("country", sa.Text(), nullable=False),
        sa.Column("city", sa.Text(), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("languages_json", sa.Text(), nullable=False),
        sa.Column("specialties_json", sa.Text(), nullable=False),
        sa.Column("offers_video_epuja", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("vedic_cert_id", sa.Text(), nullable=False),
        sa.Column("kyc_status", sa.Text(), nullable=False),
        sa.Column("rating", sa.Float(), nullable=False, server_default="5.0"),
        sa.Column("completed_pujas", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("available", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint("kyc_status IN ('PENDING', 'VERIFIED', 'REJECTED')", name="ck_gurujis_kyc_status"),
    )
    op.create_table(
        "bookings",
        sa.Column("booking_id", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("puja_id", sa.Text(), sa.ForeignKey("pujas.puja_id"), nullable=False),
        sa.Column("puja_name", sa.Text(), nullable=False),
        sa.Column("delivery_mode", sa.Text(), nullable=False),
        sa.Column("guruji_id", sa.Text()),
        sa.Column("guruji_name", sa.Text()),
        sa.Column("temple_location", sa.Text()),
        sa.Column("meeting_url", sa.Text()),
        sa.Column("distance_km", sa.Float()),
        sa.Column("eta_minutes", sa.Integer()),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("include_samagri", sa.Integer(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("total_amount_minor", sa.Integer(), nullable=False),
        sa.Column("payment_provider", sa.Text(), nullable=False),
        sa.Column("scheduled_at_utc", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("otp_code", sa.Text(), nullable=False),
        sa.Column("payment_status", sa.Text(), nullable=False, server_default="PENDING"),
        sa.Column("provider_order_id", sa.Text()),
        sa.Column("provider_payment_id", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_table(
        "predictions",
        sa.Column("prediction_id", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("outcome_accurate", sa.Integer()),
        sa.Column("user_notes", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_table(
        "habits",
        sa.Column("habit_id", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Text(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("planet_focus", sa.Text(), nullable=False),
        sa.Column("target_days", sa.Integer(), nullable=False),
        sa.Column("completed_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_checkin_date", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_table(
        "audit_logs",
        sa.Column("log_id", sa.Text(), primary_key=True),
        sa.Column("actor_user_id", sa.Text()),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target_id", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_index("ix_birth_profiles_user_id", "birth_profiles", ["user_id"])
    op.create_index("ix_bookings_user_id", "bookings", ["user_id"])
    op.create_index("ix_predictions_user_id", "predictions", ["user_id"])
    op.create_index("ix_habits_user_id", "habits", ["user_id"])
    op.create_index("ix_bookings_provider_order_id", "bookings", ["provider_order_id"])


def downgrade() -> None:
    op.drop_index("ix_bookings_provider_order_id", table_name="bookings")
    op.drop_index("ix_habits_user_id", table_name="habits")
    op.drop_index("ix_predictions_user_id", table_name="predictions")
    op.drop_index("ix_bookings_user_id", table_name="bookings")
    op.drop_index("ix_birth_profiles_user_id", table_name="birth_profiles")
    op.drop_table("audit_logs")
    op.drop_table("habits")
    op.drop_table("predictions")
    op.drop_table("bookings")
    op.drop_table("gurujis")
    op.drop_table("pujas")
    op.drop_table("birth_profiles")
    op.drop_table("users")
