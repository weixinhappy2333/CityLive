"""Durable cache deletion outbox; existing business rows stay unchanged."""
from alembic import op
import sqlalchemy as sa

revision = 'cf721a091203'
down_revision = 'bd712f890120'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('cache_delete_tasks',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('shop_id', sa.Integer(), sa.ForeignKey('shops.id'), nullable=False),
        sa.Column('cache_key', sa.String(255), nullable=False),
        sa.Column('state', sa.String(20), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('last_error', sa.String(100), nullable=True),
        sa.Column('request_id', sa.String(64), nullable=False),
        sa.Column('next_attempt_at', sa.DateTime(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        mysql_engine='InnoDB')
    op.create_index('ix_cache_delete_tasks_shop_id', 'cache_delete_tasks', ['shop_id'])
    op.create_index('ix_cache_delete_state_due', 'cache_delete_tasks', ['state', 'next_attempt_at'])


def downgrade():
    op.drop_table('cache_delete_tasks')
