"""Record actual authentication time for irreversible account controls."""
from alembic import op
import sqlalchemy as sa

revision = '0046'
down_revision = '0045'
branch_labels = None
depends_on = None


def upgrade():
    # Additive: an older app may continue inserting sessions during rollout.
    # Never infer recent authentication for those existing sessions.
    op.add_column('login_sessions', sa.Column('authenticated_at', sa.Float(), nullable=True))


def downgrade():
    op.drop_column('login_sessions', 'authenticated_at')
