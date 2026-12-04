"""Terminal author withdrawal preserving published revisions and old privacy."""
from alembic import op
import sqlalchemy as sa

revision = '0044'
down_revision = '0043'
branch_labels = None
depends_on = None


def upgrade():
    # Deliberately no backfill from notebook_visibility_changes: those authors
    # were promised privacy, not public archival withdrawal.
    op.create_table('notebook_author_withdrawals',
        sa.Column('note_id', sa.String(36), sa.ForeignKey('notebook_notes.id'), primary_key=True),
        sa.Column('author_id', sa.String(36), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('content_sha256', sa.String(64), nullable=False),
        sa.Column('created_at', sa.Float(), nullable=False),
        sa.Column('idempotency_key', sa.String(36), nullable=False),
        sa.Column('request_sha256', sa.String(64), nullable=False),
        sa.UniqueConstraint('author_id', 'idempotency_key', name='uq_author_withdrawal_key'))


def downgrade():
    if op.get_bind().scalar(sa.text('SELECT count(*) FROM notebook_author_withdrawals')):
        raise RuntimeError('Retain terminal author-withdrawal receipts before downgrading schema0044.')
    op.drop_table('notebook_author_withdrawals')
