"""Verified beta applications and durable reviewer/applicant notification outbox.

Revision ID: 0040
Revises: 0039
No existing account or invitation changes; no automatic email on migration.
"""
from alembic import op
import sqlalchemy as sa

revision = '0040'
down_revision = '0039'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('beta_join_requests',
        sa.Column('id', sa.String(36), primary_key=True, nullable=False),
        sa.Column('name', sa.String(100), nullable=False),
        sa.Column('email', sa.String(254), nullable=False),
        sa.Column('institution', sa.String(200), nullable=False),
        sa.Column('role', sa.String(120), nullable=False),
        sa.Column('created_at', sa.Float(), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('code_mac', sa.String(64), nullable=False),
        sa.Column('code_expires_at', sa.Float(), nullable=False),
        sa.Column('failed_attempts', sa.Integer(), nullable=False),
        sa.Column('send_count', sa.Integer(), nullable=False),
        sa.Column('last_send_key', sa.String(36), nullable=False),
        sa.Column('last_sent_at', sa.Float(), nullable=False),
        sa.Column('verified_at', sa.Float(), nullable=True),
        sa.Column('reviewed_by', sa.String(36), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('reviewed_at', sa.Float(), nullable=True),
        sa.Column('invitation_id', sa.String(36), sa.ForeignKey('beta_invitations.id'), nullable=True))
    for column in ('email','created_at','status'):
        op.create_index('ix_beta_join_requests_' + column, 'beta_join_requests', [column])
    op.create_index('uq_verified_join_email', 'beta_join_requests', ['email'], unique=True,
                    sqlite_where=sa.text('verified_at IS NOT NULL'), postgresql_where=sa.text('verified_at IS NOT NULL'))
    op.create_table('beta_join_notifications',
        sa.Column('id', sa.String(36), primary_key=True, nullable=False),
        sa.Column('request_id', sa.String(36), sa.ForeignKey('beta_join_requests.id'), nullable=False),
        sa.Column('kind', sa.String(24), nullable=False),
        sa.Column('recipient', sa.String(254), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('available_at', sa.Float(), nullable=False),
        sa.Column('lease_id', sa.String(36), nullable=True),
        sa.Column('attempted_at', sa.Float(), nullable=True))
    for column in ('request_id','status'):
        op.create_index('ix_beta_join_notifications_' + column, 'beta_join_notifications', [column])
    op.create_index('uq_join_notification_recipient', 'beta_join_notifications', ['request_id','kind','recipient'], unique=True)


def downgrade():
    connection = op.get_bind()
    if connection.scalar(sa.text('SELECT count(*) FROM beta_join_requests')):
        raise RuntimeError('Preserve join requests and reviewer decisions before downgrading schema0040')
    op.drop_table('beta_join_notifications')
    op.drop_table('beta_join_requests')
