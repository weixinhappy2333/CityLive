"""Merchant ownership and order redemption; HTTP and MySQL share the same checks."""
import hmac
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.db import get_db, now
from app.models import User, Shop, Coupon, Order
from app.schemas import MerchantCreate, ShopCreate, ShopUpdate, CouponCreate, Redeem
from app.security import admin_user, merchant_user, current_user, hash_password, user_dict, voucher_code, verify_voucher
from app.services import (shop_dict, coupon_dict, order_dict, iso, redemption_confirmation_deadline,
                          REDEMPTION_CONFIRMATION_GRACE)
from app.logging import event
from app.cache_tasks import enqueue_cache_delete, attempt_cache_delete, task_dict
from app.models import CacheDeleteTask

router = APIRouter()


def commit_unique(db, message):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, message)


@router.post('/admin/shops', status_code=201)
def create_shop(body: ShopCreate, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    shop = Shop(**body.model_dump())
    db.add(shop)
    commit_unique(db, '同名同分店已存在')
    event('shop_created', shop_id=shop.id, operator_id=user.id)
    return shop_dict(shop)


@router.post('/admin/merchants', status_code=201)
def create_merchant(body: MerchantCreate, user: User = Depends(admin_user), db: Session = Depends(get_db)):
    if db.get(Shop, body.shop_id) is None:
        raise HTTPException(404, '绑定的门店不存在，请先创建门店')
    merchant = User(username=body.username, password_hash=hash_password(body.password), role='merchant', shop_id=body.shop_id)
    db.add(merchant)
    commit_unique(db, '用户名已存在，请使用其他商家账号名')
    event('merchant_created', user_id=merchant.id, shop_id=merchant.shop_id, operator_id=user.id)
    return user_dict(merchant)


@router.get('/admin/merchants')
def list_merchants(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=50),
                   user: User = Depends(admin_user), db: Session = Depends(get_db)):
    query = select(User).where(User.role == 'merchant')
    return {'items': [user_dict(u) for u in db.scalars(query.order_by(User.id).offset((page-1)*size).limit(size))],
            'total': db.scalar(select(func.count()).select_from(query.subquery())), 'page': page, 'size': size}


@router.get('/merchant/shop')
def merchant_shop(user: User = Depends(merchant_user), db: Session = Depends(get_db)):
    return shop_dict(db.get(Shop, user.shop_id))


@router.patch('/merchant/shops/{shop_id}')
def update_shop(shop_id: int, body: ShopUpdate, user: User = Depends(merchant_user), db: Session = Depends(get_db)):
    if shop_id != user.shop_id:
        raise HTTPException(403, '不能管理其他门店')
    shop = db.get(Shop, shop_id, with_for_update=True)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(shop, key, value)
    task = enqueue_cache_delete(db, shop_id)
    commit_unique(db, '同名同分店已存在')
    result = attempt_cache_delete(task.id)
    cache = 'invalidated' if result['state'] == 'completed' else 'retry_pending'
    event('shop_updated', shop_id=shop_id, operator_id=user.id, cache=cache, task_id=task.id)
    return dict(shop=shop_dict(shop), cache=cache, cache_task=result)


@router.get('/merchant/cache-tasks')
def merchant_cache_tasks(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=50),
                         user: User = Depends(merchant_user), db: Session = Depends(get_db)):
    stmt = select(CacheDeleteTask).where(CacheDeleteTask.shop_id == user.shop_id)
    return {'items': [task_dict(t) for t in db.scalars(stmt.order_by(CacheDeleteTask.created_at.desc(), CacheDeleteTask.id)
                         .offset((page-1)*size).limit(size))],
            'total': db.scalar(select(func.count()).select_from(stmt.subquery())), 'page': page, 'size': size}


@router.post('/merchant/coupons', status_code=201)
def create_coupon(body: CouponCreate, user: User = Depends(merchant_user), db: Session = Depends(get_db)):
    values = body.model_dump(exclude={'quantity'})
    for key in ['starts_at', 'ends_at', 'use_starts_at', 'use_ends_at']:
        values[key] = values[key].replace(tzinfo=None)
    if values['ends_at'] <= now():
        raise HTTPException(422, '领取截止时间必须晚于当前时间')
    coupon = Coupon(shop_id=user.shop_id, stock=body.quantity, total_quantity=body.quantity,
                    publication_status='draft', **values)
    db.add(coupon)
    db.commit()
    event('coupon_created', coupon_id=coupon.id, shop_id=user.shop_id, operator_id=user.id)
    return coupon_dict(coupon)


@router.get('/merchant/coupons')
def merchant_coupons(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=50),
                     user: User = Depends(merchant_user), db: Session = Depends(get_db)):
    stmt = select(Coupon).where(Coupon.shop_id == user.shop_id)
    return {'items': [coupon_dict(c) for c in db.scalars(stmt.order_by(Coupon.id.desc()).offset((page-1)*size).limit(size))],
            'total': db.scalar(select(func.count()).select_from(stmt.subquery())), 'page': page, 'size': size}


def set_publication(db, user, coupon_id, status):
    coupon = db.scalar(select(Coupon).where(Coupon.id == coupon_id).with_for_update().execution_options(populate_existing=True))
    if coupon is None:
        raise HTTPException(404, '优惠券不存在')
    if coupon.shop_id != user.shop_id:
        raise HTTPException(403, '不能管理其他门店的优惠券')
    if status == 'published' and coupon.ends_at <= now():
        raise HTTPException(409, '领取时间已结束，不能发布')
    coupon.publication_status = status
    db.commit()
    event('coupon_publication', coupon_id=coupon.id, state=status, operator_id=user.id)
    return coupon_dict(coupon)


@router.post('/merchant/coupons/{coupon_id}/publish')
def publish_coupon(coupon_id: int, user: User = Depends(merchant_user), db: Session = Depends(get_db)):
    return set_publication(db, user, coupon_id, 'published')


@router.post('/merchant/coupons/{coupon_id}/withdraw')
def withdraw_coupon(coupon_id: int, user: User = Depends(merchant_user), db: Session = Depends(get_db)):
    return set_publication(db, user, coupon_id, 'withdrawn')


@router.get('/merchant/orders')
def merchant_orders(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=50),
                    user: User = Depends(merchant_user), db: Session = Depends(get_db)):
    stmt = select(Order).where(Order.shop_id == user.shop_id)
    return {'items': [order_dict(o) for o in db.scalars(stmt.order_by(Order.id.desc()).offset((page-1)*size).limit(size))],
            'total': db.scalar(select(func.count()).select_from(stmt.subquery())), 'page': page, 'size': size}


@router.get('/orders/{order_id}/voucher')
def own_voucher(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if order is None:
        raise HTTPException(404, '未找到本人的订单')
    return {'order_id': order.id, 'code': voucher_code(order), 'status': order_dict(order)['status']}


def check_redeemable(db, order, *, confirm_request=False):
    """Called with the order row locked by either redemption path or its owner."""
    # Coupon publication is deliberately irrelevant after an order was claimed.
    if order.status != 'claimed':
        raise HTTPException(409, '该券已经核销，不能重复使用')
    instant = now()  # Read after acquiring the row lock.
    if instant < order.valid_from:
        raise HTTPException(409, '尚未到使用时间')
    if confirm_request:
        deadline = redemption_confirmation_deadline(order)
        if deadline is None or order.redemption_requested_at > instant:
            raise HTTPException(409, '没有在券使用期限内提交的核销申请')
        if instant >= deadline:
            raise HTTPException(409, '确认超时，已过商家确认截止时间')
    elif instant >= order.valid_until:
        raise HTTPException(409, '该券已经过期')
    coupon = db.get(Coupon, order.coupon_id)
    if coupon.shop_id != order.shop_id:
        raise HTTPException(409, '券与订单的适用门店不一致')
    return instant


def complete_redemption(db, user, order, *, confirm_request=False):
    if order.shop_id != user.shop_id:
        raise HTTPException(403, '该券不适用于本门店')
    instant = check_redeemable(db, order, confirm_request=confirm_request)
    order.status, order.redeemed_at, order.redeemed_by = 'redeemed', instant, user.id
    db.commit()
    event('order_redeemed', order_id=order.id, shop_id=order.shop_id, operator_id=user.id)
    return order_dict(order)


def redeem_order(db, user, code):
    order_id, nonce = verify_voucher(code)
    order = db.scalar(select(Order).where(Order.id == order_id).with_for_update().execution_options(populate_existing=True))
    if order is None or not hmac.compare_digest(order.voucher_nonce, nonce):
        raise HTTPException(422, '核销凭证无效')
    return complete_redemption(db, user, order)


@router.post('/orders/{order_id}/redemption-request')
def request_redemption(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    # Owner is part of the query; absent and someone else's order both return404.
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id)
                      .with_for_update().execution_options(populate_existing=True))
    if order is None:
        raise HTTPException(404, '未找到本人的订单')
    instant = check_redeemable(db, order)
    if order.redemption_requested_at is None:
        order.redemption_requested_at = instant
        db.commit()
        event('redemption_requested', order_id=order.id, shop_id=order.shop_id, user_id=user.id)
    return order_dict(order, instant)


@router.get('/merchant/redemption-requests')
def pending_redemptions(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=50),
                        user: User = Depends(merchant_user), db: Session = Depends(get_db)):
    instant = now()
    stmt = select(Order).where(Order.shop_id == user.shop_id, Order.status == 'claimed',
                               Order.valid_from <= Order.redemption_requested_at,
                               Order.redemption_requested_at < Order.valid_until,
                               Order.redemption_requested_at <= instant,
                               Order.valid_until > instant - REDEMPTION_CONFIRMATION_GRACE)
    rows = db.scalars(stmt.order_by(Order.redemption_requested_at.desc(), Order.id.desc())
                      .offset((page-1)*size).limit(size))
    return {'items': [order_dict(o, instant) for o in rows],
            'total': db.scalar(select(func.count()).select_from(stmt.subquery())),
            'page': page, 'size': size, 'checked_at': iso(instant)}


def confirm_redemption_request(db, user, order_id):
    order = db.scalar(select(Order).where(Order.id == order_id).with_for_update()
                      .execution_options(populate_existing=True))
    if order is None:
        raise HTTPException(404, '订单不存在')
    if order.shop_id != user.shop_id:
        raise HTTPException(403, '该券不适用于本门店')
    if order.redemption_requested_at is None:
        raise HTTPException(409, '顾客尚未申请核销')
    return complete_redemption(db, user, order, confirm_request=True)


@router.post('/merchant/redemption-requests/{order_id}/confirm')
def confirm_requested_redemption(order_id: int, user: User = Depends(merchant_user), db: Session = Depends(get_db)):
    return confirm_redemption_request(db, user, order_id)


@router.post('/merchant/redeem')
def redeem(body: Redeem, user: User = Depends(merchant_user), db: Session = Depends(get_db)):
    return redeem_order(db, user, body.code)
