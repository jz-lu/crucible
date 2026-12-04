"""Optional applicant background and motivation, private to access administrators.

Revision ID: 0042
Revises: 0041
Existing requests receive an empty answer. No notification or access change.
"""
from alembic import op
import sqlalchemy as sa

revision = '0042'
down_revision = '0041'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('beta_join_requests', sa.Column('about', sa.Text(), nullable=False, server_default=sa.text("''")))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM beta_join_requests WHERE about <> ''")):
        raise RuntimeError('Preserve applicant background and motivation before downgrading schema0042')
    op.drop_column('beta_join_requests', 'about')
