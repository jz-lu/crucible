"""Reviewer alerts and retryable email delivery, without submission content."""
from alembic import op
import sqlalchemy as sa

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("review_alerts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("recipient_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("event_key", sa.String(160), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("route", sa.String(240), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("seen_at", sa.Float(), nullable=True),
        sa.Column("emailed_at", sa.Float(), nullable=True),
        sa.Column("available_at", sa.Float(), nullable=False),
        sa.Column("lease_until", sa.Float(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.UniqueConstraint("recipient_id", "event_key", name="uq_review_alert_event"))
    op.create_index("ix_review_alerts_recipient_id", "review_alerts", ["recipient_id"])
    op.create_index("ix_review_alerts_available_at", "review_alerts", ["available_at"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM review_alerts")).scalar():
        raise RuntimeError("Preserve reviewer alerts before downgrading.")
    op.drop_table("review_alerts")
