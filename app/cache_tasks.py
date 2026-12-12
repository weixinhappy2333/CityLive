"""MySQL outbox: shop update and task commit together; Redis is post-commit only."""
import uuid
from datetime import timedelta
from redis.exceptions import RedisError
from sqlalchemy import select
from app.config import settings
from app.db import SessionLocal, now
from app.models import CacheDeleteTask
from app.services import redis_client, iso
from app.logging import event, request_id


def enqueue_cache_delete(db, shop_id):
    task = CacheDeleteTask(id=str(uuid.uuid4()), shop_id=shop_id,
                           cache_key=f'{settings().cache_prefix}:{shop_id}', request_id=request_id.get())
    db.add(task)
    return task


def task_dict(task):
    return dict(id=task.id, shop_id=task.shop_id, cache_key=task.cache_key, state=task.state,
                attempts=task.attempts, last_error=task.last_error, request_id=task.request_id,
                next_attempt_at=iso(task.next_attempt_at), created_at=iso(task.created_at),
                completed_at=iso(task.completed_at) if task.completed_at else None)


def _attempt(db, task):
    task.attempts += 1
    try:
        # A missing key is success too. Crash after DELETE/before COMMIT is safe to retry.
        redis_client().delete(task.cache_key)
    except RedisError as exc:
        task.last_error = type(exc).__name__  # Never persist connection strings or credentials.
        delay = min(settings().cache_delete_retry_seconds * 2 ** min(task.attempts - 1, 16),
                    settings().cache_delete_retry_max_seconds)
        task.next_attempt_at = now() + timedelta(seconds=delay)
    else:
        task.state, task.completed_at = 'completed', now()
        # Keep last_error to show the last failure even after eventual success.
    db.commit()
    data = task_dict(task)
    event('cache_delete_attempt', task_id=task.id, shop_id=task.shop_id, state=task.state,
          attempts=task.attempts, error_type=task.last_error, next_attempt_at=data['next_attempt_at'],
          origin_request_id=task.request_id)
    return data


def attempt_cache_delete(task_id):
    with SessionLocal() as db:
        task = db.scalar(select(CacheDeleteTask).where(CacheDeleteTask.id == task_id).with_for_update())
        if task is None:
            return None
        if task.state == 'completed':
            return task_dict(task)
        return _attempt(db, task)


def retry_cache_deletes(batch_size=20):
    # One row/transaction: other worker instances skip locked work; process death releases locks.
    for _ in range(batch_size):
        with SessionLocal() as db:
            task = db.scalar(select(CacheDeleteTask).where(CacheDeleteTask.state == 'pending',
                             CacheDeleteTask.next_attempt_at <= now()).order_by(CacheDeleteTask.next_attempt_at)
                             .limit(1).with_for_update(skip_locked=True))
            if task is None:
                return
            _attempt(db, task)
