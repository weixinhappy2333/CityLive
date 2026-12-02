import base64
import hashlib
import hmac
import json
import secrets
import time
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from app.config import settings
from app.db import get_db
from app.models import User

bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 260_000).hex()
    return f'{salt}${digest}'


def verify_password(password, stored):
    salt, digest = stored.split('$')
    result = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 260_000).hex()
    return hmac.compare_digest(result, digest)


def issue_token(user_id):
    secret = settings().session_secret
    if len(secret) < 32:
        raise HTTPException(503, '请先配置 SESSION_SECRET（至少 32 字符）')
    payload = base64.urlsafe_b64encode(json.dumps({'uid': user_id, 'exp': int(time.time()) + 28800}).encode()).decode()
    signature = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f'{payload}.{signature}'


def current_user(credentials: HTTPAuthorizationCredentials = Depends(bearer), db: Session = Depends(get_db)):
    try:
        payload, signature = credentials.credentials.split('.')
        if len(settings().session_secret) < 32:
            raise ValueError()
        expected = hmac.new(settings().session_secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise ValueError('Invalid signature')
        data = json.loads(base64.urlsafe_b64decode(payload))
        if data['exp'] <= time.time():
            raise ValueError('Expired token')
        user = db.get(User, int(data['uid']))
        if user is None:
            raise ValueError('Unknown user')
        return user
    except (AttributeError, ValueError, KeyError, AssertionError, TypeError):
        raise HTTPException(401, '请登录；登录状态无效或已过期')


def admin_user(user: User = Depends(current_user)):
    if user.role != 'admin':
        raise HTTPException(403, '仅管理员可管理通知事件')
    return user
