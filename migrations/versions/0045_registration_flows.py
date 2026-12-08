"""Temporary, encrypted signup proof and durable verification delivery."""
from alembic import op
import sqlalchemy as sa

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("registration_flows",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("binding_hash", sa.String(64), nullable=False),
        sa.Column("session_hash", sa.String(64), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("mailbox_key", sa.String(64), nullable=True),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("encrypted", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False),
        sa.Column("verified_at", sa.Float(), nullable=True),
        sa.Column("code_expires_at", sa.Float(), nullable=True),
        sa.Column("code_mac", sa.String(64), nullable=True),
        sa.Column("guesses", sa.Integer(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("last_sent_at", sa.Float(), nullable=True),
        sa.Column("last_send_id", sa.String(36), nullable=True),
        sa.Column("completed_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("completed_at", sa.Float(), nullable=True),
        sa.Column("completion_id", sa.String(36), nullable=True),
        sa.Column("completion_hash", sa.String(64), nullable=True),
        sa.Column("session_receipt", sa.Text(), nullable=True))
    for name in ("session_hash", "expires_at"):
        op.create_index("ix_registration_flows_" + name, "registration_flows", [name])
    op.create_table("registration_mail",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("flow_id", sa.String(36), sa.ForeignKey("registration_flows.id"), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.Float(), nullable=False),
        sa.Column("lease_id", sa.String(36), nullable=True),
        sa.Column("lease_until", sa.Float(), nullable=True))
    for name in ("flow_id", "state", "available_at"):
        op.create_index("ix_registration_mail_" + name, "registration_mail", [name])
    op.create_table("registration_oauth",
        sa.Column("state_hash", sa.String(64), sa.ForeignKey("github_flows.state_hash", ondelete="CASCADE"), primary_key=True),
        sa.Column("flow_id", sa.String(36), sa.ForeignKey("registration_flows.id", ondelete="CASCADE"), nullable=False, unique=True))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM registration_flows")):
        raise RuntimeError("Disable new signup and expire temporary flows before removing schema0045. Accounts must be retained.")
    op.drop_table("registration_oauth")
    op.drop_table("registration_mail")
    op.drop_table("registration_flows")
