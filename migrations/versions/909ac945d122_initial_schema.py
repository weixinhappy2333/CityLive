"""initial_schema"""
from alembic import op
import sqlalchemy as sa
revision = '909ac945d122'
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('shops', sa.Column('id', sa.Integer(), nullable=False), sa.Column('name', sa.String(length=100), nullable=False), sa.Column('branch', sa.String(length=100), nullable=False), sa.Column('address', sa.String(length=200), nullable=False), sa.Column('district', sa.String(length=50), nullable=False), sa.Column('is_open', sa.Boolean(), nullable=False), sa.Column('hours', sa.String(length=100), nullable=False), sa.Column('latitude', sa.String(length=30), nullable=False), sa.Column('longitude', sa.String(length=30), nullable=False), sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('name', 'branch', name='uq_shop_branch'), mysql_engine='InnoDB')
    op.create_index(op.f('ix_shops_district'), 'shops', ['district'], unique=False)
    op.create_index(op.f('ix_shops_name'), 'shops', ['name'], unique=False)
    op.create_table('users', sa.Column('id', sa.Integer(), nullable=False), sa.Column('username', sa.String(length=50), nullable=False), sa.Column('password_hash', sa.String(length=200), nullable=False), sa.Column('role', sa.String(length=15), nullable=False), sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('username'), mysql_engine='InnoDB')
    op.create_table('coupons', sa.Column('id', sa.Integer(), nullable=False), sa.Column('shop_id', sa.Integer(), nullable=False), sa.Column('title', sa.String(length=150), nullable=False), sa.Column('stock', sa.Integer(), nullable=False), sa.Column('starts_at', sa.DateTime(), nullable=False), sa.Column('ends_at', sa.DateTime(), nullable=False), sa.CheckConstraint('stock >= 0', name='ck_stock_nonnegative'), sa.ForeignKeyConstraint(['shop_id'], ['shops.id']), sa.PrimaryKeyConstraint('id'), mysql_engine='InnoDB')
    op.create_index(op.f('ix_coupons_ends_at'), 'coupons', ['ends_at'], unique=False)
    op.create_index(op.f('ix_coupons_shop_id'), 'coupons', ['shop_id'], unique=False)
    op.create_table('policies', sa.Column('id', sa.Integer(), nullable=False), sa.Column('shop_id', sa.Integer(), nullable=False), sa.Column('title', sa.String(length=180), nullable=False), sa.Column('version', sa.Integer(), nullable=False), sa.Column('body', sa.Text(), nullable=False), sa.Column('effective_from', sa.DateTime(), nullable=False), sa.Column('effective_to', sa.DateTime(), nullable=False), sa.Column('updated_at', sa.DateTime(), nullable=False), sa.ForeignKeyConstraint(['shop_id'], ['shops.id']), sa.PrimaryKeyConstraint('id'), mysql_engine='InnoDB')
    op.create_index(op.f('ix_policies_shop_id'), 'policies', ['shop_id'], unique=False)
    op.create_table('orders', sa.Column('id', sa.Integer(), autoincrement=True, nullable=False), sa.Column('user_id', sa.Integer(), nullable=False), sa.Column('coupon_id', sa.Integer(), nullable=False), sa.Column('shop_id', sa.Integer(), nullable=False), sa.Column('created_at', sa.DateTime(), nullable=False), sa.Column('valid_until', sa.DateTime(), nullable=False), sa.Column('status', sa.String(length=20), nullable=False), sa.ForeignKeyConstraint(['coupon_id'], ['coupons.id']), sa.ForeignKeyConstraint(['shop_id'], ['shops.id']), sa.ForeignKeyConstraint(['user_id'], ['users.id']), sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('user_id', 'coupon_id', name='uq_user_coupon'), mysql_engine='InnoDB')
    op.create_index('ix_orders_user_created', 'orders', ['user_id', 'created_at'], unique=False)
    op.create_table('tasks', sa.Column('id', sa.String(length=36), nullable=False), sa.Column('policy_id', sa.Integer(), nullable=False), sa.Column('version', sa.Integer(), nullable=False), sa.Column('snapshot', sa.Text(), nullable=False), sa.Column('state', sa.String(length=20), nullable=False), sa.Column('attempts', sa.Integer(), nullable=False), sa.Column('error', sa.String(length=200), nullable=True), sa.Column('request_id', sa.String(length=64), nullable=False), sa.Column('lease_owner', sa.String(length=36), nullable=True), sa.Column('lease_until', sa.DateTime(), nullable=True), sa.Column('created_at', sa.DateTime(), nullable=False), sa.Column('updated_at', sa.DateTime(), nullable=False), sa.ForeignKeyConstraint(['policy_id'], ['policies.id']), sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('policy_id', 'version', name='uq_policy_version_task'), mysql_engine='InnoDB')
    op.create_index(op.f('ix_tasks_state'), 'tasks', ['state'], unique=False)
    op.create_table('outbox', sa.Column('id', sa.Integer(), autoincrement=True, nullable=False), sa.Column('task_id', sa.String(length=36), nullable=False), sa.Column('published_at', sa.DateTime(), nullable=True), sa.Column('last_error', sa.String(length=100), nullable=True), sa.ForeignKeyConstraint(['task_id'], ['tasks.id']), sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('task_id'), mysql_engine='InnoDB')

def downgrade():
    op.drop_table('outbox')
    op.drop_table('tasks')
    op.drop_table('orders')
    op.drop_table('policies')
    op.drop_table('coupons')
    op.drop_table('users')
    op.drop_table('shops')
