"""Atomic fixed window per verified account; fail open only for Redis errors."""
import math
from fastapi import HTTPException
from redis.exceptions import RedisError
from app.config import settings
from app.services import redis_client
from app.logging import event

SCRIPT = '''
local count = redis.call('INCR', KEYS[1])
if count == 1 or redis.call('PTTL', KEYS[1]) < 0 then
    redis.call('PEXPIRE', KEYS[1], ARGV[1])
end
return {count, redis.call('PTTL', KEYS[1])}
'''


def check_claim_limit(user_id):
    cfg = settings()
    if not cfg.claim_rate_enabled:
        return
    try:
        count, ttl = redis_client().eval(SCRIPT, 1, f'{cfg.claim_rate_prefix}:{user_id}',
                                         cfg.claim_rate_window_seconds * 1000)
    except RedisError as exc:
        event('claim_rate_degraded', user_id=user_id, error_type=type(exc).__name__, policy='mysql_continue')
        return
    if count > cfg.claim_rate_limit:
        retry = max(1, math.ceil(ttl / 1000))
        event('claim_rate_rejected', user_id=user_id, count=count, retry_after=retry)
        raise HTTPException(429, '领取请求过于频繁，请稍后重试', headers={'Retry-After': str(retry)})
    event('claim_rate_allowed', user_id=user_id, count=count)
