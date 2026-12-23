"""Remove implicit UTC default from user timezone preference.

New registrations must supply a detected IANA timezone. Existing rows retain
their stored value so this migration does not silently rewrite user preferences.
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_remove_timezone_default"
down_revision = "0005_booking_otp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "users",
        "preferred_timezone",
        existing_type=sa.Text(),
        server_default=None,
    )


def downgrade() -> None:
    op.alter_column(
        "users",
        "preferred_timezone",
        existing_type=sa.Text(),
        server_default="UTC",
    )
