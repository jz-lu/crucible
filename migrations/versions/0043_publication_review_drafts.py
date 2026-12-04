"""Private reviewer drafts and internal author-flag explanations."""
from alembic import op
import hashlib
import json
import sqlalchemy as sa

revision = '0043'
down_revision = '0042'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('notebook_publication_review_drafts',
        sa.Column('publication_id', sa.String(36), sa.ForeignKey('notebook_publications.id'), primary_key=True),
        sa.Column('reviewer_id', sa.String(36), sa.ForeignKey('users.id'), primary_key=True),
        sa.Column('requested_at', sa.Float(), nullable=False),
        sa.Column('content_sha256', sa.String(64), nullable=False),
        sa.Column('decision', sa.String(32), nullable=True),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('flag_author', sa.Boolean(), nullable=False),
        sa.Column('flag_reason', sa.Text(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('updated_at', sa.Float(), nullable=False),
        sa.Column('save_key', sa.String(36), nullable=False),
        sa.Column('save_sha256', sa.String(64), nullable=False),
        sa.UniqueConstraint('reviewer_id', 'save_key', name='uq_review_draft_save_key'))
    op.create_table('notebook_author_flag_reasons',
        sa.Column('event_id', sa.String(36), sa.ForeignKey('access_events.id'), primary_key=True),
        sa.Column('publication_id', sa.String(36), sa.ForeignKey('notebook_publications.id'), nullable=False),
        sa.Column('reviewer_id', sa.String(36), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('created_at', sa.Float(), nullable=False))
    op.create_index('ix_notebook_author_flag_reasons_publication_id', 'notebook_author_flag_reasons', ['publication_id'])
    # Older note-review flags used AccessEvent alone. Preserve their original
    # order so a later admin clear remains effective; do not create new flags.
    connection = op.get_bind()
    metadata = sa.MetaData()
    access = sa.Table('access_events',metadata,autoload_with=connection)
    moderation = sa.Table('account_moderation_events',metadata,autoload_with=connection)
    for event in connection.execute(sa.select(access).where(
            access.c.action == 'publication_author_flagged')).mappings():
        if connection.scalar(sa.select(moderation.c.id).where(moderation.c.id == event['id'])):
            continue
        if not event['actor_id']:
            raise RuntimeError('A legacy publication flag has no reviewer; reconcile its audit before upgrading.')
        connection.execute(moderation.insert().values(id=event['id'],user_id=event['user_id'],
            actor_id=event['actor_id'],action='flag',created_at=event['created_at'],
            note='Flag recorded during publication review; the legacy audit has no private explanation.',
            request_sha256=hashlib.sha256(json.dumps(['legacy_publication_flag',event['id']],
                separators=(',',':')).encode()).hexdigest()))


def downgrade():
    connection = op.get_bind()
    for name in ['notebook_publication_review_drafts', 'notebook_author_flag_reasons']:
        if connection.scalar(sa.text('SELECT count(*) FROM '+name)):
            raise RuntimeError('Preserve private reviewer drafts and flag explanations before downgrading schema0043.')
    op.drop_table('notebook_author_flag_reasons')
    op.drop_table('notebook_publication_review_drafts')
