"""MySQL transactional outbox -> Redis Streams -> idempotent in-app notifications.

Only stable event IDs cross Redis. Delivery is at least once; unique(event_id)
and a MySQL row lock guarantee one notification effect per committed order.
"""
import time
from datetime import timedelta
from redis.exceptions import RedisError, ResponseError
from sqlalchemy import select
from app.config import settings
from app.db import SessionLocal, now
from app.models import NotificationEvent, Notification, Order, Coupon
from app.services import redis_client, iso
from app.logging import event, request_id


def ensure_group(client):
    try:
        client.xgroup_create(settings().stream_name, settings().stream_group, id='0', mkstream=True)
    except ResponseError as exc:
        if 'BUSYGROUP' not in str(exc):
            raise


def event_dict(row):
    return dict(id=row.id, order_id=row.order_id, state=row.state, publish_attempts=row.publish_attempts,
                delivery_attempts=row.delivery_attempts, last_error=row.last_error, request_id=row.request_id,
                created_at=iso(row.created_at), published_at=iso(row.published_at) if row.published_at else None,
                completed_at=iso(row.completed_at) if row.completed_at else None)


def publish_pending(client=None, limit=20):
    client = client or redis_client()
    count = 0
    for _ in range(limit):
        with SessionLocal() as db:
            row = db.scalar(select(NotificationEvent).where(NotificationEvent.state == 'queued',
                            NotificationEvent.next_attempt_at <= now()).order_by(NotificationEvent.created_at)
                            .with_for_update(skip_locked=True).limit(1))
            if not row:
                break
            marker = request_id.set(row.request_id)
            begin = time.perf_counter()
            try:
                row.publish_attempts += 1
                message_id = client.xadd(settings().stream_name, {'event_id': row.id})
                row.state = 'published'
                row.published_at = now()
                row.last_error = None
                db.commit()
                event('notification_published', event_id=row.id, order_id=row.order_id,
                      attempt=row.publish_attempts, message_id=message_id,
                      elapsed_ms=round((time.perf_counter()-begin)*1000))
                count += 1
            except RedisError as exc:
                row.last_error = type(exc).__name__
                row.next_attempt_at = now() + timedelta(seconds=min(2 ** min(row.publish_attempts, 5), 30))
                db.commit()
                event('notification_publish_retry', event_id=row.id, order_id=row.order_id,
                      attempt=row.publish_attempts, error_type=row.last_error,
                      next_attempt_at=iso(row.next_attempt_at), elapsed_ms=round((time.perf_counter()-begin)*1000))
                break
            finally:
                request_id.reset(marker)
    return count


def recover_published():
    cutoff = now() - timedelta(seconds=settings().redelivery_seconds)
    with SessionLocal() as db:
        rows = list(db.scalars(select(NotificationEvent).where(NotificationEvent.state == 'published',
                       NotificationEvent.published_at < cutoff).with_for_update(skip_locked=True).limit(50)))
        for row in rows:
            row.state = 'queued'
            row.next_attempt_at = now()
            marker = request_id.set(row.request_id)
            event('notification_republish_due', event_id=row.id, order_id=row.order_id)
            request_id.reset(marker)
        db.commit()
    return len(rows)


def deliver_event(event_id, before_insert=None):
    """Notification INSERT + completed state commit together; ACK happens later.

    before_insert is a fault injection hook for tests, never exposed through HTTP.
    """
    begin = time.perf_counter()
    trace_id, order_id = 'notification-worker', None
    try:
        with SessionLocal() as db:
            row = db.get(NotificationEvent, event_id, with_for_update=True)
            if not row:
                event('notification_unknown_event', event_id=event_id)
                return 'missing'
            trace_id, order_id = row.request_id, row.order_id
            marker = request_id.set(trace_id)
            try:
                if row.state == 'completed':
                    event('notification_duplicate', event_id=event_id, order_id=order_id)
                    return 'completed'
                if row.state == 'failed':
                    return 'failed'
                if before_insert:
                    before_insert()
                order = db.get(Order, row.order_id)
                coupon = db.get(Coupon, order.coupon_id)
                row.delivery_attempts += 1
                db.add(Notification(event_id=row.id, order_id=order.id, user_id=row.user_id,
                     title='优惠券领取成功', body=f'您已领取「{coupon.title}」，订单 #{order.id}，'
                     f'适用门店 {order.shop_id}，有效期至 {iso(order.valid_until)}。'))
                row.state = 'completed'
                row.completed_at = now()
                row.last_error = None
                db.commit()
                event('notification_completed', event_id=event_id, order_id=order_id,
                      attempt=row.delivery_attempts, elapsed_ms=round((time.perf_counter()-begin)*1000))
                return 'completed'
            finally:
                request_id.reset(marker)
    except Exception as exc:
        with SessionLocal() as db:
            row = db.get(NotificationEvent, event_id, with_for_update=True)
            if not row or row.state == 'completed':
                return 'completed' if row else 'missing'
            row.delivery_attempts += 1
            row.last_error = type(exc).__name__
            row.state = 'failed' if row.delivery_attempts >= settings().max_delivery_attempts else 'queued'
            row.next_attempt_at = now() + timedelta(seconds=min(2 ** row.delivery_attempts, 30))
            db.commit()
            marker = request_id.set(trace_id)
            event('notification_delivery_failed', event_id=event_id, order_id=order_id,
                  state=row.state, attempt=row.delivery_attempts, error_type=type(exc).__name__,
                  elapsed_ms=round((time.perf_counter()-begin)*1000))
            request_id.reset(marker)
            return row.state


def consume_once(client=None, consumer='worker-1', block=500):
    client = client or redis_client()
    ensure_group(client)
    stream, group = settings().stream_name, settings().stream_group
    entries = []
    for pending in client.xpending_range(stream, group, '-', '+', 20):
        if pending['time_since_delivered'] >= settings().redelivery_seconds * 1000:
            entries.extend(client.xclaim(stream, group, consumer, settings().redelivery_seconds * 1000,
                                         [pending['message_id']]))
    if not entries:
        groups = client.xreadgroup(group, consumer, {stream: '>'}, count=20, block=block)
        entries = groups[0][1] if groups else []
    results = []
    for message_id, fields in entries:
        event_id = fields.get('event_id', '')
        state = deliver_event(event_id)
        client.xack(stream, group, message_id)
        results.append(dict(message_id=message_id, event_id=event_id, state=state))
    return results
