"""Reviewer-only account flags, notes and immutable moderation receipts.

Revision ID: 0041
Revises: 0040
Adds history only; no existing account, flag, session or access is changed.
"""
from alembic import op
import sqlalchemy as sa

revision = '0041'
down_revision = '0040'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('account_moderation_events',
        sa.Column('id',sa.String(36),primary_key=True,nullable=False),
        sa.Column('user_id',sa.String(36),sa.ForeignKey('users.id'),nullable=False),
        sa.Column('actor_id',sa.String(36),sa.ForeignKey('users.id'),nullable=False),
        sa.Column('action',sa.String(16),nullable=False),
        sa.Column('note',sa.Text(),nullable=False),
        sa.Column('created_at',sa.Float(),nullable=False),
        sa.Column('request_sha256',sa.String(64),nullable=False),
        sa.CheckConstraint("action IN ('flag','clear_flag','suspend','restore')",name='ck_account_moderation_action'))
    op.create_index('ix_account_moderation_user_created','account_moderation_events',['user_id','created_at','id'])


def downgrade():
    if op.get_bind().scalar(sa.text('SELECT count(*) FROM account_moderation_events')):
        raise RuntimeError('Preserve account moderation history before downgrading schema0041')
    op.drop_table('account_moderation_events')
