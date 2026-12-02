from datetime import datetime
from sqlalchemy import String, Integer, ForeignKey, UniqueConstraint, Index, DateTime, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base, now


class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(15), default='user')


class Shop(Base):
    __tablename__ = 'shops'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), index=True)
    branch: Mapped[str] = mapped_column(String(100))
    address: Mapped[str] = mapped_column(String(200))
    district: Mapped[str] = mapped_column(String(50), index=True)
    is_open: Mapped[bool] = mapped_column(default=True)
    hours: Mapped[str] = mapped_column(String(100), default='09:00–21:00')
    latitude: Mapped[str] = mapped_column(String(30), default='31.2304')
    longitude: Mapped[str] = mapped_column(String(30), default='121.4737')
    __table_args__ = (UniqueConstraint('name', 'branch', name='uq_shop_branch'),)


class Coupon(Base):
    __tablename__ = 'coupons'
    id: Mapped[int] = mapped_column(primary_key=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey('shops.id'), index=True)
    title: Mapped[str] = mapped_column(String(150))
    stock: Mapped[int] = mapped_column(Integer)
    starts_at: Mapped[datetime] = mapped_column(DateTime)
    ends_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    __table_args__ = (CheckConstraint('stock >= 0', name='ck_stock_nonnegative'),)


class Order(Base):
    __tablename__ = 'orders'
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    coupon_id: Mapped[int] = mapped_column(ForeignKey('coupons.id'))
    shop_id: Mapped[int] = mapped_column(ForeignKey('shops.id'))
    created_at: Mapped[datetime] = mapped_column(default=now)
    valid_until: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), default='claimed')
    __table_args__ = (UniqueConstraint('user_id', 'coupon_id', name='uq_user_coupon'),
                      Index('ix_orders_user_created', 'user_id', 'created_at'))


class NotificationEvent(Base):
    __tablename__ = 'notification_events'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    state: Mapped[str] = mapped_column(String(20), default='queued')
    publish_attempts: Mapped[int] = mapped_column(default=0)
    delivery_attempts: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(String(100), nullable=True)
    request_id: Mapped[str] = mapped_column(String(64))
    next_attempt_at: Mapped[datetime] = mapped_column(default=now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=now)
    __table_args__ = (Index('ix_event_state_due', 'state', 'next_attempt_at'),)


class Notification(Base):
    __tablename__ = 'notifications'
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(ForeignKey('notification_events.id'), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    order_id: Mapped[int] = mapped_column(ForeignKey('orders.id'))
    title: Mapped[str] = mapped_column(String(150))
    body: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(default=now)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    __table_args__ = (Index('ix_notifications_user_id', 'user_id', 'id'),)
