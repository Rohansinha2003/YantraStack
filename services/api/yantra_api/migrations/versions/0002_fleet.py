"""Fleet: what a member allows, and enough about its devices to work with them from the hub

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('nodes', schema=None) as batch_op:
        batch_op.add_column(sa.Column('allow', sa.String(length=16), nullable=False, server_default='stop'))
        batch_op.add_column(sa.Column('problem', sa.String(length=200), nullable=False, server_default=''))
    with op.batch_alter_table('devices', schema=None) as batch_op:
        batch_op.add_column(sa.Column('capabilities', sa.JSON(), nullable=False, server_default='[]'))
        batch_op.add_column(sa.Column('armed_until', sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table('application_installations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('state', sa.String(length=16), nullable=False, server_default='stopped'))


def downgrade() -> None:
    with op.batch_alter_table('application_installations', schema=None) as batch_op:
        batch_op.drop_column('state')
    with op.batch_alter_table('devices', schema=None) as batch_op:
        batch_op.drop_column('armed_until')
        batch_op.drop_column('capabilities')
    with op.batch_alter_table('nodes', schema=None) as batch_op:
        batch_op.drop_column('problem')
        batch_op.drop_column('allow')
