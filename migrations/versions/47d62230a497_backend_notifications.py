"""backend_notifications"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql
revision = '47d62230a497'
down_revision = '909ac945d122'
branch_labels = None
depends_on = None

def upgrade():
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table('notification_events'):
        op.create_table('notification_events', sa.Column('id', sa.String(length=36), nullable=False), sa.Column('order_id', sa.Integer(), nullable=False), sa.Column('user_id', sa.Integer(), nullable=False), sa.Column('state', sa.String(length=20), nullable=False), sa.Column('publish_attempts', sa.Integer(), nullable=False), sa.Column('delivery_attempts', sa.Integer(), nullable=False), sa.Column('last_error', sa.String(length=100), nullable=True), sa.Column('request_id', sa.String(length=64), nullable=False), sa.Column('next_attempt_at', sa.DateTime(), nullable=False), sa.Column('published_at', sa.DateTime(), nullable=True), sa.Column('completed_at', sa.DateTime(), nullable=True), sa.Column('created_at', sa.DateTime(), nullable=False), sa.ForeignKeyConstraint(['order_id'], ['orders.id']), sa.ForeignKeyConstraint(['user_id'], ['users.id']), sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('order_id'), mysql_engine='InnoDB')
        op.create_index('ix_event_state_due', 'notification_events', ['state', 'next_attempt_at'], unique=False)
    if not inspector.has_table('notifications'):
        op.create_table('notifications', sa.Column('id', sa.Integer(), autoincrement=True, nullable=False), sa.Column('event_id', sa.String(length=36), nullable=False), sa.Column('user_id', sa.Integer(), nullable=False), sa.Column('order_id', sa.Integer(), nullable=False), sa.Column('title', sa.String(length=150), nullable=False), sa.Column('body', sa.String(length=500), nullable=False), sa.Column('created_at', sa.DateTime(), nullable=False), sa.Column('read_at', sa.DateTime(), nullable=True), sa.ForeignKeyConstraint(['event_id'], ['notification_events.id']), sa.ForeignKeyConstraint(['order_id'], ['orders.id']), sa.ForeignKeyConstraint(['user_id'], ['users.id']), sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('event_id'), mysql_engine='InnoDB')
        op.create_index('ix_notifications_user_id', 'notifications', ['user_id', 'id'], unique=False)
    op.drop_table('outbox')
    op.drop_table('tasks')
    op.drop_table('policies')

def downgrade():
    op.create_table('policies', sa.Column('id', mysql.INTEGER(), autoincrement=True, nullable=False), sa.Column('shop_id', mysql.INTEGER(), autoincrement=False, nullable=False), sa.Column('title', mysql.VARCHAR(collation='utf8mb4_unicode_ci', length=180), nullable=False), sa.Column('version', mysql.INTEGER(), autoincrement=False, nullable=False), sa.Column('body', mysql.TEXT(collation='utf8mb4_unicode_ci'), nullable=False), sa.Column('effective_from', mysql.DATETIME(), nullable=False), sa.Column('effective_to', mysql.DATETIME(), nullable=False), sa.Column('updated_at', mysql.DATETIME(), nullable=False), sa.ForeignKeyConstraint(['shop_id'], ['shops.id'], name=op.f('policies_ibfk_1')), sa.PrimaryKeyConstraint('id'), mysql_collate='utf8mb4_unicode_ci', mysql_default_charset='utf8mb4', mysql_engine='InnoDB')
    op.create_index(op.f('ix_policies_shop_id'), 'policies', ['shop_id'], unique=False)
    op.create_table('tasks', sa.Column('id', mysql.VARCHAR(collation='utf8mb4_unicode_ci', length=36), nullable=False), sa.Column('policy_id', mysql.INTEGER(), autoincrement=False, nullable=False), sa.Column('version', mysql.INTEGER(), autoincrement=False, nullable=False), sa.Column('snapshot', mysql.TEXT(collation='utf8mb4_unicode_ci'), nullable=False), sa.Column('state', mysql.VARCHAR(collation='utf8mb4_unicode_ci', length=20), nullable=False), sa.Column('attempts', mysql.INTEGER(), autoincrement=False, nullable=False), sa.Column('error', mysql.VARCHAR(collation='utf8mb4_unicode_ci', length=200), nullable=True), sa.Column('request_id', mysql.VARCHAR(collation='utf8mb4_unicode_ci', length=64), nullable=False), sa.Column('lease_owner', mysql.VARCHAR(collation='utf8mb4_unicode_ci', length=36), nullable=True), sa.Column('lease_until', mysql.DATETIME(), nullable=True), sa.Column('created_at', mysql.DATETIME(), nullable=False), sa.Column('updated_at', mysql.DATETIME(), nullable=False), sa.ForeignKeyConstraint(['policy_id'], ['policies.id'], name=op.f('tasks_ibfk_1')), sa.PrimaryKeyConstraint('id'), mysql_collate='utf8mb4_unicode_ci', mysql_default_charset='utf8mb4', mysql_engine='InnoDB')
    op.create_index(op.f('uq_policy_version_task'), 'tasks', ['policy_id', 'version'], unique=True)
    op.create_index(op.f('ix_tasks_state'), 'tasks', ['state'], unique=False)
    op.create_table('outbox', sa.Column('id', mysql.INTEGER(), autoincrement=True, nullable=False), sa.Column('task_id', mysql.VARCHAR(collation='utf8mb4_unicode_ci', length=36), nullable=False), sa.Column('published_at', mysql.DATETIME(), nullable=True), sa.Column('last_error', mysql.VARCHAR(collation='utf8mb4_unicode_ci', length=100), nullable=True), sa.ForeignKeyConstraint(['task_id'], ['tasks.id'], name=op.f('outbox_ibfk_1')), sa.PrimaryKeyConstraint('id'), mysql_collate='utf8mb4_unicode_ci', mysql_default_charset='utf8mb4', mysql_engine='InnoDB')
    op.create_index(op.f('task_id'), 'outbox', ['task_id'], unique=True)
    op.drop_table('notifications')
    op.drop_table('notification_events')
