import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
import pytest
from fastapi import HTTPException
from sqlalchemy import select, func, text
from app.db import SessionLocal, now
from app.models import Coupon, Order
from app.services import claim_coupon, redis_client
from app.config import settings


def coupon(db, cid, stock=1, start=None, end=None):
    row = Coupon(id=cid, shop_id=12, title='隔离数据库验收券', stock=stock,
                 starts_at=start or now()-timedelta(days=1), ends_at=end or now()+timedelta(days=1))
    db.add(row); db.commit()
    return cid


def test_teaching_primary_key_and_missing(client):
    a = client.get('/shop/12'); b = client.get('/shop/18')
    assert a.status_code == b.status_code == 200
    assert a.json()['id'] == 12 and b.json()['id'] == 18
    assert a.json()['name'] == b.json()['name'] and a.json()['branch'] != b.json()['branch']
    assert client.get('/shop/999999').status_code == 404
    assert client.get('/shop/0').status_code == 422


def test_search_pagination_and_input(client):
    assert client.get('/shops', params={'name':'拾光咖啡'}).json()['total'] == 2
    assert client.get('/shops', params={'shop_id':18}).json()['items'][0]['id'] == 18
    assert len(client.get('/shops?size=1&page=2').json()['items']) == 1
    assert client.get('/shops?size=100').status_code == 422
    assert client.get('/shops?page=0').status_code == 422
    assert client.get('/shops?name=%25').json()['total'] == 0


def test_mysql_innodb_schema(db):
    rows = db.execute(text("SELECT ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ('coupons','orders')")).scalars().all()
    assert rows == ['InnoDB','InnoDB']
    constraints = db.execute(text("SHOW INDEX FROM orders")).mappings().all()
    assert any(r['Key_name']=='uq_user_coupon' and r['Non_unique']==0 for r in constraints)


def test_retry_never_decrements_twice(client, alice, db):
    cid=coupon(db, 9001, 3)
    first=client.post(f'/coupons/{cid}/claim',json={'shop_id':12},headers=alice)
    second=client.post(f'/coupons/{cid}/claim',json={'shop_id':12},headers=alice)
    assert first.status_code==201 and second.status_code==200
    assert first.json()['order']['id']==second.json()['order']['id'] and second.json()['replayed']
    db.expire_all(); assert db.get(Coupon,cid).stock==2


def test_failure_after_decrement_rolls_back_inventory_and_order(db):
    cid=coupon(db, 9002)
    def fail(): raise RuntimeError('injected insert failure after stock decrement')
    with pytest.raises(RuntimeError): claim_coupon(db, 1, cid, 12, after_decrement=fail)
    db.expire_all()
    assert db.get(Coupon,cid).stock==1
    assert db.scalar(select(func.count()).select_from(Order).where(Order.coupon_id==cid))==0


def test_two_independent_connections_race_last_coupon(db):
    cid=coupon(db,9003)
    barrier=threading.Barrier(2)
    def race(uid):
        with SessionLocal() as session:
            connection_id=session.execute(text('SELECT CONNECTION_ID()')).scalar()
            barrier.wait(timeout=5)
            try:
                order,replayed=claim_coupon(session,uid,cid,12)
                return {'user':uid,'connection_id':connection_id,'status':201,'order':order,'replayed':replayed}
            except HTTPException as exc:
                return {'user':uid,'connection_id':connection_id,'status':exc.status_code,'detail':exc.detail}
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(race,[1,2]))
    db.expire_all()
    count=db.scalar(select(func.count()).select_from(Order).where(Order.coupon_id==cid))
    evidence={'database':'real MySQL cityhub_test','responses':results,'stock_after':db.get(Coupon,cid).stock,'order_count':count}
    Path('evidence').mkdir(exist_ok=True)
    Path('evidence/concurrency.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    assert len({r['connection_id'] for r in results})==2
    assert sorted(r['status'] for r in results)==[201,409]
    assert evidence['stock_after']==0 and count==1


def test_concurrent_same_user_is_idempotent(db):
    cid=coupon(db,9004,2); barrier=threading.Barrier(2)
    def race(_):
        with SessionLocal() as session:
            session.connection();barrier.wait(timeout=5)
            return claim_coupon(session,1,cid,12)
    with ThreadPoolExecutor(2) as pool: results=list(pool.map(race,[1,1]))
    db.expire_all();assert db.get(Coupon,cid).stock==1
    assert results[0][0]['id']==results[1][0]['id']


def test_expiry_shop_and_order_authorization(client,alice,db):
    cid=coupon(db,9005,end=now()-timedelta(hours=1))
    assert client.post(f'/coupons/{cid}/claim',headers=alice,json={'shop_id':12}).status_code==409
    cid=coupon(db,9006)
    assert client.post(f'/coupons/{cid}/claim',headers=alice,json={'shop_id':18}).status_code==409
    order=client.post(f'/coupons/{cid}/claim',headers=alice,json={'shop_id':12}).json()['order']
    bob_token=client.post('/auth/login',json={'username':'bob','password':settings().demo_password}).json()['access_token']
    assert client.get('/orders/'+str(order['id']),headers={'Authorization':'Bearer '+bob_token}).status_code==404
    assert client.get('/orders/'+str(order['id']),headers=alice).status_code==200
    assert client.get('/orders/me').status_code==401
    assert client.get('/orders/me',headers={'Authorization':'Bearer forged'}).status_code==401


def test_cache_miss_hit_and_unavailable_fallback(client,monkeypatch):
    redis_client().delete(settings().cache_prefix+':12')
    assert client.get('/shop/12').headers['X-Cache']=='miss'
    assert client.get('/shop/12').headers['X-Cache']=='hit'
    monkeypatch.setattr(settings(),'redis_url','redis://127.0.0.1:19998/0')
    result=client.get('/shop/12')
    assert result.status_code==200 and result.headers['X-Cache']=='unavailable'
    assert result.json()['id']==12


def test_request_id_and_roles(client,alice):
    response=client.get('/shop/12',headers={'X-Request-ID':'proof-request-12'})
    assert response.headers['X-Request-ID']=='proof-request-12'
    assert client.get('/admin/events',headers=alice).status_code==403
    assert client.get('/admin/events').status_code==401
    assert client.post('/auth/login',json={'username':'alice','password':'wrong'}).status_code==401
