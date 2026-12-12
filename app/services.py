import json
import uuid
from datetime import timedelta
from fastapi import HTTPException
from redis import Redis
from redis.exceptions import RedisError
from redis.retry import Retry
from redis.backoff import NoBackoff
from sqlalchemy import select, update, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.config import settings
from app.db import now
from app.models import Shop, Coupon, Order, NotificationEvent, Notification
from app.logging import event, request_id


def redis_client():
    return Redis.from_url(settings().redis_url, decode_responses=True, socket_connect_timeout=.3,
                          socket_timeout=1, retry=Retry(NoBackoff(), 0))


def iso(value):
    return value.isoformat(timespec='seconds') + 'Z'


def shop_dict(shop):
    return {k: getattr(shop, k) for k in ('id', 'name', 'branch', 'address', 'district', 'is_open', 'hours', 'latitude', 'longitude')}


def get_shop(db: Session, shop_id: int, cache=True):
    key = f'{settings().cache_prefix}:{shop_id}'
    status = 'bypass'
    if cache:
        try:
            found = redis_client().get(key)
            if found:
                event('shop_read', shop_id=shop_id, cache='hit', key=key)
                return json.loads(found), 'hit'
            status = 'miss'
        except RedisError:
            status = 'unavailable'
    # Hold a shared row lock through cache fill. A merchant update cannot commit
    # and delete the key before a delayed old reader writes its stale value back.
    shop = (db.scalar(select(Shop).where(Shop.id == shop_id).with_for_update(read=True)
                      .execution_options(populate_existing=True))
            if cache and status == 'miss' else db.get(Shop, shop_id))
    if not shop:
        raise HTTPException(404, '门店不存在')
    data = shop_dict(shop)
    if cache and status != 'unavailable':
        try:
            redis_client().setex(key, settings().cache_ttl, json.dumps(data, ensure_ascii=False))
        except RedisError:
            status = 'unavailable'
    event('shop_read', shop_id=shop_id, cache=status, key=key)
    return data, status


def list_shops(db, name=None, shop_id=None, district=None, page=1, size=10):
    stmt = select(Shop)
    if name:
        # Prefix matching can use a B-tree index; user '%'/'_' remain literals.
        stmt = stmt.where(Shop.name.startswith(name, autoescape=True))
    if shop_id is not None:
        stmt = stmt.where(Shop.id == shop_id)
    if district:
        stmt = stmt.where(Shop.district == district)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = [shop_dict(s) for s in db.scalars(stmt.order_by(Shop.id).offset((page-1)*size).limit(size))]
    return {'items': rows, 'total': total, 'page': page, 'size': size}


def public_coupons(db, shop_id):
    get_shop(db, shop_id, cache=False)
    instant = now()
    return [coupon_dict(c, instant) for c in db.scalars(select(Coupon).where(
        Coupon.shop_id == shop_id, Coupon.publication_status != 'draft').order_by(Coupon.id))]


def coupon_dict(c, instant=None):
    instant = instant or now()
    state = ('withdrawn' if c.publication_status != 'published' else 'expired' if instant >= c.ends_at
             else 'upcoming' if instant < c.starts_at else 'sold_out' if c.stock == 0 else 'available')
    return dict(id=c.id, shop_id=c.shop_id, title=c.title, stock=c.stock, total_quantity=c.total_quantity,
                publication_status=c.publication_status, starts_at=iso(c.starts_at), ends_at=iso(c.ends_at),
                use_starts_at=iso(c.use_starts_at), use_ends_at=iso(c.use_ends_at),
                available=state == 'available', state=state)


REDEMPTION_CONFIRMATION_GRACE = timedelta(minutes=5)


def redemption_confirmation_deadline(order):
    requested_at = order.redemption_requested_at
    if requested_at is not None and order.valid_from <= requested_at < order.valid_until:
        return order.valid_until + REDEMPTION_CONFIRMATION_GRACE
    return None


def order_dict(order, instant=None):
    instant = now() if instant is None else instant
    deadline = redemption_confirmation_deadline(order)
    awaiting_confirmation = order.status == 'claimed' and deadline is not None
    return dict(id=order.id, user_id=order.user_id, coupon_id=order.coupon_id, shop_id=order.shop_id,
                created_at=iso(order.created_at), valid_from=iso(order.valid_from), valid_until=iso(order.valid_until),
                redeemed_at=iso(order.redeemed_at) if order.redeemed_at else None, redeemed_by=order.redeemed_by,
                redemption_requested_at=iso(order.redemption_requested_at) if order.redemption_requested_at else None,
                redemption_confirm_by=iso(deadline) if deadline is not None else None,
                redemption_pending=awaiting_confirmation and order.redemption_requested_at <= instant < deadline,
                redemption_timed_out=awaiting_confirmation and instant >= deadline,
                status=order.status if order.status != 'claimed' else 'expired' if instant >= order.valid_until
                else 'upcoming' if instant < order.valid_from else 'claimed')


def claim_coupon(db: Session, user_id: int, coupon_id: int, shop_id: int, after_decrement=None, before_new_claim=None):
    """One commit boundary. Test-only callback injects a failure; never exposed by HTTP."""
    try:
        existing = db.scalar(select(Order).where(Order.user_id == user_id, Order.coupon_id == coupon_id))
        if existing:
            if existing.shop_id != shop_id:
                raise HTTPException(409, '优惠券不属于目标门店')
            data = order_dict(existing)
            db.rollback()
            event('coupon_claim_replayed', coupon_id=coupon_id, order_id=data['id'])
            return data, True
        # Replays bypass throttling. No inventory UPDATE/order INSERT has happened yet.
        if before_new_claim:
            before_new_claim(user_id)
        # Lock first, then read current coupon dates/stock. A wait must not reuse
        # a coupon snapshot or a timestamp taken before another transaction.
        coupon = db.scalar(select(Coupon).where(Coupon.id == coupon_id).with_for_update().execution_options(populate_existing=True))
        if not coupon:
            raise HTTPException(404, '优惠券不存在')
        if coupon.shop_id != shop_id:
            raise HTTPException(409, '优惠券不属于目标门店')
        instant = now()
        # InnoDB conditional UPDATE takes a row lock and rechecks stock after waiting.
        result = db.execute(update(Coupon).where(Coupon.id == coupon_id, Coupon.shop_id == shop_id,
                            Coupon.stock > 0, Coupon.starts_at <= instant, Coupon.ends_at > instant,
                            Coupon.publication_status == 'published')
                            .values(stock=Coupon.stock - 1).execution_options(synchronize_session=False))
        if result.rowcount != 1:
            db.rollback()
            # A simultaneous retry by the same user may have won the row lock.
            prior = db.scalar(select(Order).where(Order.user_id == user_id, Order.coupon_id == coupon_id))
            if prior:
                return order_dict(prior), True
            raise HTTPException(409, '已售罄、未开始、已过期或已下架')
        if after_decrement:
            after_decrement()
        order = Order(user_id=user_id, coupon_id=coupon_id, shop_id=shop_id,
                      valid_from=coupon.use_starts_at, valid_until=coupon.use_ends_at)
        db.add(order)
        db.flush()
        result_data = order_dict(order)
        notification_event = NotificationEvent(id=str(uuid.uuid4()), order_id=order.id,
                                              user_id=user_id, request_id=request_id.get())
        db.add(notification_event)
        db.flush()
        db.commit()
        event('coupon_claim', coupon_id=coupon_id, order_id=order.id, event_id=notification_event.id, outcome='created')
        return result_data, False
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(Order).where(Order.user_id == user_id, Order.coupon_id == coupon_id))
        if existing:
            return order_dict(existing), True
        raise
    except Exception:
        db.rollback()
        event('coupon_claim_rolled_back', coupon_id=coupon_id)
        raise


def my_orders(db, user_id, page=1, size=10):
    total = db.scalar(select(func.count()).select_from(Order).where(Order.user_id == user_id))
    items = db.scalars(select(Order).where(Order.user_id == user_id).order_by(Order.id.desc()).offset((page-1)*size).limit(size))
    return {'items': [order_dict(o) for o in items], 'total': total, 'page': page, 'size': size}


def own_order(db, user_id, order_id):
    # Same 404 for absent and another user's order, avoiding an existence oracle.
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user_id))
    if not order:
        raise HTTPException(404, '未找到本人的订单')
    return order_dict(order)


def notification_dict(row):
    return dict(id=row.id, event_id=row.event_id, order_id=row.order_id, title=row.title, body=row.body,
                created_at=iso(row.created_at), read_at=iso(row.read_at) if row.read_at else None)


def my_notifications(db, user_id, page=1, size=10):
    total = db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == user_id))
    rows = db.scalars(select(Notification).where(Notification.user_id == user_id).order_by(Notification.id.desc())
                      .offset((page-1)*size).limit(size))
    return {'items': [notification_dict(n) for n in rows], 'total': total, 'page': page, 'size': size}


def mark_notification_read(db, user_id, notification_id):
    row = db.scalar(select(Notification).where(Notification.id == notification_id, Notification.user_id == user_id).with_for_update())
    if not row:
        raise HTTPException(404, '未找到本人的通知')
    if row.read_at is None:
        row.read_at = now()
    db.commit()
    return notification_dict(row)
