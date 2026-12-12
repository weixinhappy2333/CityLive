from fastapi import APIRouter, Depends, Request, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.db import get_db
from app.models import User, AuthSession
from app.schemas import Register
from app.security import current_user, bearer, token_hash, hash_password, user_dict, lock_rate_buckets
from app.logging import event

router = APIRouter()


@router.post('/auth/register', status_code=201)
def register(body: Register, request: Request, db: Session = Depends(get_db)):
    remote = request.client.host if request.client else 'unknown'
    rows = lock_rate_buckets(db, [(f'register-ip:{remote}', 20)], 3600)
    for row in rows:
        row.attempts += 1
    db.commit()  # Count duplicate attempts too; independent of the account insert.
    user = User(username=body.username, password_hash=hash_password(body.password), role='user', shop_id=None)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, '用户名已存在，请选择其他名称')
    event('user_registered', user_id=user.id)
    return user_dict(user)


@router.post('/auth/logout')
def logout(user: User = Depends(current_user), credentials: HTTPAuthorizationCredentials = Depends(bearer),
           db: Session = Depends(get_db)):
    db.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash(credentials.credentials)))
    db.commit()
    event('logout_succeeded', user_id=user.id)
    return {'logged_out': True}
