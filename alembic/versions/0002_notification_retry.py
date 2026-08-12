"""Add notification retry scheduling and worker leases."""
from alembic import op
import sqlalchemy as sa

revision = "0002_notification_retry"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("notification_deliveries")}
    if "next_attempt_at" not in columns:
        op.add_column("notification_deliveries", sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True))
    if "locked_until" not in columns:
        op.add_column("notification_deliveries", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("notification_deliveries", "locked_until")
    op.drop_column("notification_deliveries", "next_attempt_at")
