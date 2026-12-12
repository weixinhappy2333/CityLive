"""Real MySQL tests for account boundaries, merchant ownership and redemption."""
import hashlib
import hmac
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
import pytest
from fastapi import HTTPException
from sqlalchemy import select, text
from app.db import SessionLocal, now
from app.models import User, AuthSession, AuthThrottle, Coupon, Order
from app.security import hash_password, verify_password, voucher_code, token_hash
from app.commerce import redeem_order
from app.config import settings, Settings
from app.services import claim_coupon, redis_client

PASSWORD = 'TestOnly_secure_12345'


def unique(prefix='u'):
    return prefix + secrets.token_hex(6)


def login(client, name, password=PASSWORD):
    response=client.post('/auth/login',json={'username':name,'password':password})
    assert response.status_code==200, response.json()
    return {'Authorization':'Bearer '+response.json()['access_token']}


@pytest.fixture
def admin(client):
    return login(client,'admin',settings().demo_password)


@pytest.fixture
def merchant(client,admin):
    name=unique('m')
    result=client.post('/admin/merchants',headers=admin,json={'username':name,'password':PASSWORD,'shop_id':12})
    assert result.status_code==201
    return login(client,name),result.json()


def new_coupon(db, **values):
    row=Coupon(shop_id=12,title='商家流程隔离测试',stock=2,
               starts_at=now()-timedelta(days=1),ends_at=now()+timedelta(days=1),**values)
    db.add(row);db.commit()
    return row


def coupon_body(**overrides):
    body={'title':'发券测试','quantity':1,'starts_at':(now()-timedelta(minutes=5)).isoformat()+'Z',
          'ends_at':(now()+timedelta(days=1)).isoformat()+'Z',
          'use_starts_at':(now()-timedelta(minutes=1)).isoformat()+'Z',
          'use_ends_at':(now()+timedelta(days=3)).isoformat()+'Z'}
    return body|overrides


def test_register_duplicate_and_role_injection(client,db):
    name=unique()
    body={'username':name,'password':PASSWORD}
    r=client.post('/auth/register',json=body)
    assert r.status_code==201 and r.json()['role']=='user' and r.json()['shop_id'] is None
    assert client.post('/auth/register',json=body|{'username':name.upper()}).status_code==409
    assert client.post('/auth/register',json=body|{'role':'admin'}).status_code==422
    assert client.post('/auth/register',json=body|{'username':unique(),'password':'short'}).status_code==422
    user=db.get(User,r.json()['id'])
    assert user.password_hash.startswith('pbkdf2_sha256$600000$') and PASSWORD not in user.password_hash
    assert verify_password(PASSWORD,user.password_hash)


def test_logout_expiry_and_hashed_sessions(client,db):
    name=unique()
    client.post('/auth/register',json={'username':name,'password':PASSWORD})
    headers=login(client,name);token=headers['Authorization'].split()[1]
    session=db.get(AuthSession,token_hash(token))
    assert session and session.token_hash!=token
    assert client.get('/auth/me',headers=headers).status_code==200
    assert client.post('/auth/logout',headers=headers).status_code==200
    assert client.get('/auth/me',headers=headers).status_code==401
    headers=login(client,name)
    db.rollback();session=db.get(AuthSession,token_hash(headers['Authorization'].split()[1]))
    session.expires_at=now()-timedelta(seconds=1);db.commit()
    assert client.get('/auth/me',headers=headers).status_code==401
    assert client.get('/auth/me',headers={'Authorization':'Bearer forged'}).status_code==401


def test_legacy_password_upgrades_on_login(client,db):
    name=unique();salt='123abc'
    digest=hashlib.pbkdf2_hmac('sha256',PASSWORD.encode(),salt.encode(),260000).hex()
    row=User(username=name,password_hash=salt+'$'+digest,role='user');db.add(row);db.commit()
    login(client,name);db.refresh(row)
    assert row.password_hash.startswith('pbkdf2_sha256$600000$')


def test_login_rate_limit_and_window_recovery(client,db,monkeypatch):
    monkeypatch.setattr(settings(),'login_failure_limit',2)
    name=unique();client.post('/auth/register',json={'username':name,'password':PASSWORD})
    for _ in range(2):
        assert client.post('/auth/login',json={'username':name,'password':'wrong'}).status_code==401
    rejected=client.post('/auth/login',json={'username':name,'password':PASSWORD})
    assert rejected.status_code==429 and int(rejected.headers['Retry-After'])>0
    key=hmac.new(settings().session_secret.encode(),f'login-account:{name}'.encode(),hashlib.sha256).hexdigest()
    row=db.get(AuthThrottle,key);row.expires_at=now()-timedelta(seconds=1);db.commit()
    assert client.post('/auth/login',json={'username':name,'password':PASSWORD}).status_code==200


def test_admin_and_merchant_ownership(client,admin,alice,merchant,db):
    headers,identity=merchant
    assert client.post('/admin/merchants',headers=alice,json={'username':unique(),'password':PASSWORD,'shop_id':12}).status_code==403
    assert client.post('/admin/merchants',headers=admin,json={'username':unique(),'password':PASSWORD,'shop_id':999999}).status_code==404
    assert client.patch('/merchant/shops/18',headers=headers,json={'hours':'00:00'}).status_code==403
    assert client.get('/merchant/shop',headers=alice).status_code==403
    assert client.post('/merchant/coupons/181/publish',headers=headers).status_code==403
    assert client.post('/merchant/coupons/181/withdraw',headers=headers).status_code==403
    assert client.post('/merchant/coupons',headers=headers,json=coupon_body()|{'shop_id':18}).status_code==422


def test_shop_update_invalidates_real_redis(client,merchant,db):
    headers,_=merchant
    previous=client.get('/shop/12').json()['hours']
    client.get('/shop/12')
    result=client.patch('/merchant/shops/12',headers=headers,json={'hours':'08:15–22:15'})
    assert result.status_code==200 and result.json()['cache']=='invalidated'
    detail=client.get('/shop/12')
    assert detail.headers['X-Cache']=='miss' and detail.json()['hours']=='08:15–22:15'
    assert client.get('/shop/12').headers['X-Cache']=='hit'
    client.patch('/merchant/shops/12',headers=headers,json={'hours':previous})


def test_draft_publish_withdraw_existing_order_still_usable(client,merchant,alice,db):
    headers,identity=merchant
    body=coupon_body(quantity=2)
    r=client.post('/merchant/coupons',headers=headers,json=body);assert r.status_code==201
    cid=r.json()['id']
    assert r.json()['publication_status']=='draft'
    assert all(c['id']!=cid for c in client.get('/shops/12/coupons').json()['items'])
    assert client.post(f'/coupons/{cid}/claim',headers=alice,json={'shop_id':12}).status_code==409
    assert client.post(f'/merchant/coupons/{cid}/publish',headers=headers).status_code==200
    order=client.post(f'/coupons/{cid}/claim',headers=alice,json={'shop_id':12}).json()['order']
    assert order['valid_until']==body['use_ends_at']
    assert client.post(f'/merchant/coupons/{cid}/withdraw',headers=headers).status_code==200
    bob=login(client,'bob',settings().demo_password)
    assert client.post(f'/coupons/{cid}/claim',headers=bob,json={'shop_id':12}).status_code==409
    replay=client.post(f'/coupons/{cid}/claim',headers=alice,json={'shop_id':12})
    assert replay.status_code==200 and replay.json()['order']['id']==order['id']
    db.expire_all();assert db.get(Coupon,cid).stock==1
    credential=client.get(f"/orders/{order['id']}/voucher",headers=alice).json()['code']
    redeemed=client.post('/merchant/redeem',headers=headers,json={'code':credential})
    assert redeemed.status_code==200 and redeemed.json()['status']=='redeemed'
    assert redeemed.json()['redeemed_by']==identity['id']
    assert client.post('/merchant/redeem',headers=headers,json={'code':credential}).status_code==409


@pytest.mark.parametrize('condition,expected', [('expired',409),('future',409),('foreign',403),('tampered',422)])
def test_redemption_boundaries(client,merchant,db,alice,condition,expected):
    headers,_=merchant
    row=new_coupon(db)
    order_data,_=claim_coupon(db,1,row.id,12)
    order=db.get(Order,order_data['id'])
    if condition=='expired':order.valid_until=now()-timedelta(seconds=1)
    if condition=='future':order.valid_from=now()+timedelta(days=1)
    if condition=='foreign':order.shop_id=18
    db.commit()
    code=voucher_code(order)
    if condition=='tampered':code=code[:-1]+('0' if code[-1]!='0' else '1')
    response=client.post('/merchant/redeem',headers=headers,json={'code':code})
    assert response.status_code==expected
    db.refresh(order);assert order.status=='claimed' and order.redeemed_at is None


def test_voucher_owner_and_merchant_record_isolation(client,merchant,db,alice):
    headers,_=merchant;row=new_coupon(db)
    data,_=claim_coupon(db,2,row.id,12)
    assert client.get(f"/orders/{data['id']}/voucher",headers=alice).status_code==404
    assert client.get('/merchant/orders',headers=headers).json()['items']
    name=unique('other');db.add(User(username=name,password_hash=hash_password(PASSWORD),role='merchant',shop_id=18));db.commit()
    other=login(client,name)
    assert all(o['shop_id']==18 for o in client.get('/merchant/orders',headers=other).json()['items'])
    assert client.post('/merchant/redeem',headers=alice,json={'code':'x'*30}).status_code==403


def test_two_connections_redeem_once(db,merchant):
    _,identity=merchant;coupon=new_coupon(db)
    data,_=claim_coupon(db,1,coupon.id,12);code=voucher_code(db.get(Order,data['id']))
    gate=threading.Barrier(2)
    def race(_):
        with SessionLocal() as session:
            connection=session.scalar(text('SELECT CONNECTION_ID()'))
            actor=session.get(User,identity['id']);gate.wait(timeout=5)
            try:
                result=redeem_order(session,actor,code)
                return {'status':200,'connection_id':connection,'order':result}
            except HTTPException as exc:
                return {'status':exc.status_code,'connection_id':connection,'detail':exc.detail}
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(race,range(2)))
    assert sorted(r['status'] for r in results)==[200,409]
    assert len({r['connection_id'] for r in results})==2
    db.rollback();order=db.get(Order,data['id'])
    assert order.status=='redeemed' and order.redeemed_by==identity['id']
    import json
    Path('evidence/redemption-concurrency.json').write_text(json.dumps({'responses':results,'order_id':order.id,'result':'one redemption'},ensure_ascii=False,indent=2),encoding='utf-8')


def test_redeemed_status_is_preserved_after_expiry(client,merchant,db,alice):
    headers,_=merchant;coupon=new_coupon(db)
    data,_=claim_coupon(db,1,coupon.id,12);order=db.get(Order,data['id'])
    result=client.post('/merchant/redeem',headers=headers,json={'code':voucher_code(order)})
    assert result.status_code==200
    db.refresh(order);order.valid_until=now()-timedelta(seconds=1);db.commit()
    assert client.get(f'/orders/{order.id}',headers=alice).json()['status']=='redeemed'


def test_production_cannot_enable_demo_seed():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):Settings(environment='production',demo_seed_enabled=True)


def test_other_merchant_cannot_redeem_a_valid_order(client,admin,merchant,db):
    headers,_=merchant
    other_name=unique('foreign')
    assert client.post('/admin/merchants',headers=admin,json={'username':other_name,'password':PASSWORD,'shop_id':18}).status_code==201
    other=login(client,other_name)
    coupon=new_coupon(db);data,_=claim_coupon(db,1,coupon.id,12)
    order=db.get(Order,data['id']);code=voucher_code(order)
    assert client.post('/merchant/redeem',headers=other,json={'code':code}).status_code==403
    assert client.post('/merchant/redeem',headers=headers,json={'code':code}).status_code==200


@pytest.mark.parametrize('bad_field,bad_value',[
    ('starts_at','2099-01-01T00:00:00Z'),
    ('ends_at','2026-01-01T00:00:00'),
    ('use_ends_at','2026-01-01T00:00:00Z'),
    ('use_starts_at','2099-01-01T00:00:00Z'),
])
def test_coupon_window_validation(client,merchant,bad_field,bad_value):
    headers,_=merchant
    assert client.post('/merchant/coupons',headers=headers,json=coupon_body(**{bad_field:bad_value})).status_code==422
