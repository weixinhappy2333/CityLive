"""An order can have one durable redemption request; preserve all existing rows."""
from alembic import op
import sqlalchemy as sa

revision = 'd81208091001'
down_revision = 'cf721a091203'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('orders', sa.Column('redemption_requested_at', sa.DateTime(), nullable=True))
    op.create_index('ix_orders_shop_redemption', 'orders', ['shop_id', 'status', 'redemption_requested_at'])


def downgrade():
    op.drop_index('ix_orders_shop_redemption', table_name='orders')
    op.drop_column('orders', 'redemption_requested_at')
