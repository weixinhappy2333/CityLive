"""Revocable, expiring sessions and durable rate limits; no credentials in logs."""
import hashlib
import hmac
import secrets
from datetime import timedelta
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session
from app.config import settings
from app.db import get_db, now
from app.models import User, AuthSession, AuthThrottle
from app.logging import event

bearer = HTTPBearer(auto_error=False)
ITERATIONS = 600_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), ITERATIONS).hex()
    return f'pbkdf2_sha256${ITERATIONS}${salt}${digest}'


def verify_password(password, stored):
    try:
        parts = stored.split('$')
        if len(parts) == 2:  # Existing 260k hashes are verified then upgraded on login.
            salt, digest = parts
            iterations = 260_000
        else:
            algorithm, iterations, salt, digest = parts
            if algorithm != 'pbkdf2_sha256':
                return False
            iterations = int(iterations)
            if not 260_000 <= iterations <= 2_000_000:
                return False
        result = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), iterations).hex()
        return hmac.compare_digest(result, digest)
    except (ValueError, TypeError):
        return False


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(db, user_id):
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(token_hash=token_hash(token), user_id=user_id,
                       expires_at=now() + timedelta(seconds=settings().session_ttl_seconds)))
    return token


def user_dict(user):
    return dict(id=user.id, username=user.username, role=user.role, shop_id=user.shop_id)


def current_user(credentials: HTTPAuthorizationCredentials = Depends(bearer), db: Session = Depends(get_db)):
    if credentials is None or len(credentials.credentials) > 256:
        raise HTTPException(401, '请登录；登录状态无效或已过期')
    session = db.get(AuthSession, token_hash(credentials.credentials))
    if session is None or session.expires_at <= now():
        raise HTTPException(401, '请登录；登录状态无效或已过期')
    user = db.get(User, session.user_id)
    if user is None:
        raise HTTPException(401, '请重新登录')
    return user


def admin_user(user: User = Depends(current_user)):
    if user.role != 'admin':
        raise HTTPException(403, '仅管理员可执行此操作')
    return user


def merchant_user(user: User = Depends(current_user)):
    if user.role != 'merchant' or user.shop_id is None:
        raise HTTPException(403, '仅已绑定门店的商家可执行此操作')
    return user


def lock_rate_buckets(db, labels, window_seconds):
    """MySQL is authoritative even when Redis is down; acquire locks in stable order."""
    instant = now()
    buckets = []
    for label, limit in sorted(labels):
        key = hmac.new(settings().session_secret.encode(), label.encode(), hashlib.sha256).hexdigest()
        stmt = insert(AuthThrottle).values(bucket=key, attempts=0,
                 expires_at=instant + timedelta(seconds=window_seconds))
        db.execute(stmt.on_duplicate_key_update(bucket=stmt.inserted.bucket))
        row = db.scalar(select(AuthThrottle).where(AuthThrottle.bucket == key).with_for_update()
                        .execution_options(populate_existing=True))
        if row.expires_at <= instant:
            row.attempts, row.expires_at = 0, instant + timedelta(seconds=window_seconds)
        if row.attempts >= limit:
            retry = max(1, int((row.expires_at - instant).total_seconds()))
            db.rollback()
            event('auth_rate_limited', error_type='RateLimit')
            raise HTTPException(429, '尝试次数过多，请稍后重试', headers={'Retry-After': str(retry)})
        buckets.append(row)
    return buckets


def authenticate(db, username, password, remote):
    normalized = username.lower()
    labels = [(f'login-account:{normalized}', settings().login_failure_limit), (f'login-ip:{remote}', 30)]
    rows = lock_rate_buckets(db, labels, settings().login_window_seconds)
    user = db.scalar(select(User).where(User.username == normalized))
    # Missing users still pay the same password KDF cost.
    stored = user.password_hash if user else 'pbkdf2_sha256$600000$' + '0' * 32 + '$' + '0' * 64
    valid = verify_password(password, stored)
    if not user or not valid:
        for row in rows:
            row.attempts += 1
        db.commit()
        event('login_failed', error_type='InvalidCredentials')
        raise HTTPException(401, '用户名或密码错误')
    account_key = hmac.new(settings().session_secret.encode(), f'login-account:{normalized}'.encode(), hashlib.sha256).hexdigest()
    for row in rows:
        if row.bucket == account_key:
            row.attempts = 0
    if not user.password_hash.startswith(f'pbkdf2_sha256${ITERATIONS}$'):
        user.password_hash = hash_password(password)
    token = issue_token(db, user.id)
    db.commit()
    event('login_succeeded', user_id=user.id)
    return {'access_token': token, 'token_type': 'bearer', 'expires_in': settings().session_ttl_seconds,
            'user': user_dict(user)}


def voucher_code(order):
    if len(settings().session_secret) < 32:
        raise HTTPException(503, '请配置至少 32 字符的 SESSION_SECRET')
    payload = f'{order.id}.{order.voucher_nonce}'
    signature = hmac.new(settings().session_secret.encode(), ('voucher:v1:' + payload).encode(), hashlib.sha256).hexdigest()
    return payload + '.' + signature


def verify_voucher(code):
    try:
        order_id, nonce, signature = code.split('.')
        expected = hmac.new(settings().session_secret.encode(), f'voucher:v1:{order_id}.{nonce}'.encode(), hashlib.sha256).hexdigest()
        if len(settings().session_secret) < 32 or not hmac.compare_digest(expected, signature):
            raise ValueError()
        return int(order_id), nonce
    except (ValueError, TypeError):
        raise HTTPException(422, '核销凭证无效，请让用户从本人券包重新复制')
