"""Add merchant ownership, claim/use windows, vouchers and durable auth.

Existing coupon publication/windows and order validity are backfilled, never reset.
"""
from alembic import op
import sqlalchemy as sa

revision = 'bd712f890120'
down_revision = '47d62230a497'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('shop_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_users_shop', 'users', 'shops', ['shop_id'], ['id'])
    op.create_index('ix_users_shop_id', 'users', ['shop_id'])
    op.add_column('coupons', sa.Column('total_quantity', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('coupons', sa.Column('publication_status', sa.String(20), nullable=False, server_default='published'))
    op.add_column('coupons', sa.Column('use_starts_at', sa.DateTime(), nullable=True))
    op.add_column('coupons', sa.Column('use_ends_at', sa.DateTime(), nullable=True))
    op.execute('UPDATE coupons c SET total_quantity = stock + (SELECT COUNT(*) FROM orders o WHERE o.coupon_id=c.id), use_starts_at=starts_at, use_ends_at=ends_at')
    op.alter_column('coupons', 'use_starts_at', existing_type=sa.DateTime(), nullable=False)
    op.alter_column('coupons', 'use_ends_at', existing_type=sa.DateTime(), nullable=False)
    op.add_column('orders', sa.Column('valid_from', sa.DateTime(), nullable=True))
    op.add_column('orders', sa.Column('voucher_nonce', sa.String(32), nullable=True))
    op.add_column('orders', sa.Column('redeemed_at', sa.DateTime(), nullable=True))
    op.add_column('orders', sa.Column('redeemed_by', sa.Integer(), nullable=True))
    op.execute("UPDATE orders o JOIN coupons c ON c.id=o.coupon_id SET o.valid_from=c.starts_at, o.voucher_nonce=REPLACE(UUID(),'-','')")
    op.alter_column('orders', 'valid_from', existing_type=sa.DateTime(), nullable=False)
    op.alter_column('orders', 'voucher_nonce', existing_type=sa.String(32), nullable=False)
    op.create_unique_constraint('uq_orders_voucher_nonce', 'orders', ['voucher_nonce'])
    op.create_foreign_key('fk_orders_redeemed_by', 'orders', 'users', ['redeemed_by'], ['id'])
    op.create_index('ix_orders_shop_id', 'orders', ['shop_id', 'id'])
    op.create_table('auth_sessions',
                    sa.Column('token_hash', sa.String(64), primary_key=True),
                    sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
                    sa.Column('expires_at', sa.DateTime(), nullable=False), mysql_engine='InnoDB')
    op.create_index('ix_auth_sessions_user_id', 'auth_sessions', ['user_id'])
    op.create_index('ix_auth_sessions_expires_at', 'auth_sessions', ['expires_at'])
    op.create_table('auth_throttles',
                    sa.Column('bucket', sa.String(64), primary_key=True),
                    sa.Column('attempts', sa.Integer(), nullable=False),
                    sa.Column('expires_at', sa.DateTime(), nullable=False), mysql_engine='InnoDB')
    op.create_index('ix_auth_throttles_expires_at', 'auth_throttles', ['expires_at'])


def downgrade():
    op.drop_table('auth_throttles')
    op.drop_table('auth_sessions')
    op.drop_constraint('fk_orders_redeemed_by', 'orders', type_='foreignkey')
    op.drop_index('ix_orders_shop_id', 'orders')
    op.drop_constraint('uq_orders_voucher_nonce', 'orders', type_='unique')
    for name in ['redeemed_by', 'redeemed_at', 'voucher_nonce', 'valid_from']:
        op.drop_column('orders', name)
    for name in ['use_ends_at', 'use_starts_at', 'publication_status', 'total_quantity']:
        op.drop_column('coupons', name)
    op.drop_constraint('fk_users_shop', 'users', type_='foreignkey')
    op.drop_index('ix_users_shop_id', 'users')
    op.drop_column('users', 'shop_id')
