"""Single-use unassigned invitations and tracked reviewer email delivery.

Revision ID: 0039
Revises: 0038
Existing signup campaigns retain their multi-recipient behavior.
"""
from alembic import op
import sqlalchemy as sa

revision = '0039'
down_revision = '0038'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('beta_signup_links') as batch:
        batch.alter_column('expires_at', existing_type=sa.Float(), nullable=True)
        batch.add_column(sa.Column('single_use', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch.add_column(sa.Column('batch_id', sa.String(36), nullable=True))
        batch.add_column(sa.Column('redeemed_by', sa.String(36), nullable=True))
        batch.add_column(sa.Column('redeemed_at', sa.Float(), nullable=True))
        batch.add_column(sa.Column('assigned_email', sa.String(254), nullable=True))
        batch.add_column(sa.Column('assigned_at', sa.Float(), nullable=True))
        batch.add_column(sa.Column('assigned_by', sa.String(36), nullable=True))
        batch.create_foreign_key('fk_signup_redeemed_by', 'users', ['redeemed_by'], ['id'])
        batch.create_foreign_key('fk_signup_assigned_by', 'users', ['assigned_by'], ['id'])
        batch.create_check_constraint('ck_signup_redemption', '(redeemed_at IS NULL) = (redeemed_by IS NULL)')
        batch.create_check_constraint('ck_signup_assignment', '(assigned_email IS NULL) = (assigned_at IS NULL)')
        batch.create_index('ix_beta_signup_links_batch_id', ['batch_id'])
    op.create_table('beta_invitation_deliveries',
        sa.Column('id', sa.String(36), primary_key=True, nullable=False),
        sa.Column('invitation_id', sa.String(36), sa.ForeignKey('beta_invitations.id'), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('created_at', sa.Float(), nullable=False),
        sa.Column('requested_expires_in_days', sa.Integer(), nullable=True))
    op.create_index('ix_beta_invitation_deliveries_invitation_id', 'beta_invitation_deliveries', ['invitation_id'])
    op.create_table('beta_invitation_renewals',
        sa.Column('id', sa.String(36), primary_key=True, nullable=False),
        sa.Column('invitation_id', sa.String(36), sa.ForeignKey('beta_invitations.id'), nullable=False),
        sa.Column('actor_id', sa.String(36), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('created_at', sa.Float(), nullable=False),
        sa.Column('expires_at', sa.Float(), nullable=False))
    op.create_index('ix_beta_invitation_renewals_invitation_id', 'beta_invitation_renewals', ['invitation_id'])


def downgrade():
    connection = op.get_bind()
    if (connection.scalar(sa.text('SELECT count(*) FROM beta_signup_links WHERE single_use = true'))
            or connection.scalar(sa.text('SELECT count(*) FROM beta_invitation_deliveries'))):
        raise RuntimeError('Preserve single-use invitations and delivery history before downgrading schema0039')
    op.drop_table('beta_invitation_renewals')
    op.drop_table('beta_invitation_deliveries')
    with op.batch_alter_table('beta_signup_links') as batch:
        batch.drop_index('ix_beta_signup_links_batch_id')
        batch.drop_constraint('ck_signup_redemption', type_='check')
        batch.drop_constraint('ck_signup_assignment', type_='check')
        batch.drop_constraint('fk_signup_redeemed_by', type_='foreignkey')
        batch.drop_constraint('fk_signup_assigned_by', type_='foreignkey')
        for column in ('redeemed_at', 'redeemed_by', 'batch_id', 'single_use', 'assigned_email', 'assigned_at', 'assigned_by'):
            batch.drop_column(column)
        batch.alter_column('expires_at', existing_type=sa.Float(), nullable=False)
