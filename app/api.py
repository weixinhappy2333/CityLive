import re
import time
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select, text, func
from sqlalchemy.orm import Session
from app.db import get_db, engine, now
from app.models import User, NotificationEvent
from app.security import current_user, admin_user, authenticate
from app.config import settings
from app.commerce import router as commerce_router
from app.accounts import router as accounts_router
from app.services import (get_shop, list_shops, public_coupons, claim_coupon, my_orders,
                          own_order, redis_client, my_notifications, mark_notification_read)
from app.queue import event_dict
from app.logging import event, request_id
from app.claim_limits import check_claim_limit

@asynccontextmanager
async def lifespan(app):
    if len(settings().session_secret) < 32 or settings().session_secret.startswith('CHANGE_ME'):
        raise RuntimeError('Configure a random SESSION_SECRET of at least 32 characters')
    yield


app = FastAPI(title='CityLive 商家优惠券与订单服务', version='0.5.0', lifespan=lifespan,
              description='Python Web 后端演示：MySQL 事务、权限、Redis 缓存与站内通知。全部业务数据均为自编。')
app.include_router(accounts_router)
app.include_router(commerce_router)


@app.middleware('http')
async def trace(request: Request, call_next):
    incoming = request.headers.get('X-Request-ID', '')
    trace_id = incoming if re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', incoming) else uuid.uuid4().hex
    marker = request_id.set(trace_id)
    start = time.perf_counter()
    try:
        response = await call_next(request)
        response.headers['X-Request-ID'] = trace_id
        event('http_request', method=request.method, path=request.url.path, status=response.status_code,
              elapsed_ms=round((time.perf_counter()-start)*1000))
        return response
    except Exception as exc:
        event('http_error', method=request.method, path=request.url.path, error_type=type(exc).__name__,
              elapsed_ms=round((time.perf_counter()-start)*1000))
        from starlette.responses import JSONResponse
        return JSONResponse({'detail': '服务暂时异常，请稍后重试', 'request_id': trace_id}, status_code=500,
                            headers={'X-Request-ID': trace_id})
    finally:
        request_id.reset(marker)


@app.exception_handler(HTTPException)
async def http_failure(request, exc):
    from starlette.responses import JSONResponse
    event('http_rejected', path=request.url.path, status=exc.status_code, error_type='HTTPException')
    return JSONResponse({'detail': exc.detail}, status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_failure(request, exc):
    from starlette.responses import JSONResponse
    # Never echo Pydantic's input value: the bad field may contain a password.
    errors = [{'field': '.'.join(str(p) for p in e['loc']), 'type': e['type']} for e in exc.errors()]
    event('http_rejected', path=request.url.path, status=422, error_type='RequestValidationError')
    return JSONResponse({'detail': '输入有误，请检查字段格式与范围', 'errors': errors}, status_code=422)


@app.get('/health/live')
def liveness():
    return {'status': 'alive', 'demo_seed_enabled': settings().demo_seed_enabled}


@app.get('/health/ready')
def readiness(response: Response):
    result = {}
    for name, check in (('mysql', check_mysql), ('redis', lambda: redis_client().ping())):
        try:
            check(); result[name] = 'ok'
        except Exception as exc:
            result[name] = type(exc).__name__
    response.status_code = 200 if result['mysql'] == 'ok' and result['redis'] == 'ok' else 503
    return {'status': 'ready' if response.status_code == 200 else 'degraded', 'dependencies': result,
            'business_available': result['mysql'] == 'ok', 'notifications_delayed': result['redis'] != 'ok'}


def check_mysql():
    with engine.connect() as connection:
        return connection.execute(text('SELECT 1')).scalar()


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Login(Input):
    username: str = Field(min_length=1, max_length=50, pattern=r'^[a-zA-Z0-9_]+$')
    password: str = Field(min_length=1, max_length=128)


@app.post('/auth/login')
def login(body: Login, request: Request, db: Session = Depends(get_db)):
    # Do not trust forwarded IP headers from arbitrary clients.
    return authenticate(db, body.username.strip(), body.password, request.client.host if request.client else 'unknown')


@app.get('/auth/me')
def me(user: User = Depends(current_user)):
    from app.security import user_dict
    return user_dict(user)


# Teaching entry: router -> Session dependency -> get_shop -> primary key -> JSON.
@app.get('/shop/{shop_id}')
def shop_detail(shop_id: int, response: Response, db: Session = Depends(get_db)):
    if shop_id < 1:
        raise HTTPException(422, '门店编号必须为正整数')
    data, cache = get_shop(db, shop_id)
    response.headers['X-Cache'] = cache
    return data


@app.get('/shops')
def shops(name: str | None = Query(None, max_length=100), shop_id: int | None = Query(None, ge=1),
          district: str | None = Query(None, max_length=50), page: int = Query(1, ge=1), size: int = Query(10, ge=1, le=50),
          db: Session = Depends(get_db)):
    return list_shops(db, name, shop_id, district, page, size)


@app.get('/shops/{shop_id}/coupons')
def coupons(shop_id: int, db: Session = Depends(get_db)):
    return {'items': public_coupons(db, shop_id)}


class Claim(Input):
    shop_id: int = Field(gt=0)


@app.post('/coupons/{coupon_id}/claim')
def claim(coupon_id: int, body: Claim, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if coupon_id <= 0:
        raise HTTPException(422, '券编号必须为正整数')
    data, replayed = claim_coupon(db, user.id, coupon_id, body.shop_id, before_new_claim=check_claim_limit)
    response.status_code = 200 if replayed else 201
    return {'order': data, 'replayed': replayed}


@app.get('/orders/me')
def orders(page: int = Query(1, ge=1), size: int = Query(10, ge=1, le=50),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    return my_orders(db, user.id, page, size)


@app.get('/orders/{order_id}')
def order(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return own_order(db, user.id, order_id)


@app.get('/notifications/me')
def notifications(page: int = Query(1, ge=1), size: int = Query(10, ge=1, le=50),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    return my_notifications(db, user.id, page, size)


@app.post('/notifications/{notification_id}/read')
def read_notification(notification_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return mark_notification_read(db, user.id, notification_id)


@app.get('/admin/events')
def notification_events(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=50),
                        user: User = Depends(admin_user), db: Session = Depends(get_db)):
    total = db.scalar(select(func.count()).select_from(NotificationEvent))
    rows = db.scalars(select(NotificationEvent).order_by(NotificationEvent.created_at.desc())
                      .offset((page-1)*size).limit(size))
    return {'items': [event_dict(row) for row in rows], 'total': total, 'page': page, 'size': size}


@app.post('/admin/events/{event_id}/retry')
def retry_event(event_id: str, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    row = db.get(NotificationEvent, event_id, with_for_update=True)
    if not row:
        raise HTTPException(404, '通知事件不存在')
    if row.state != 'failed':
        raise HTTPException(409, '只有失败的通知事件可以手动重试')
    row.state, row.delivery_attempts, row.next_attempt_at = 'queued', 0, now()
    db.commit()
    event('notification_manual_retry', event_id=row.id, order_id=row.order_id)
    return event_dict(row)
