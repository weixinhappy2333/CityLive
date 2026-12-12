"""Real MySQL/Redis; explicit DELETE/connection errors are fault injections."""
import json
import time
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
from fastapi import HTTPException
from redis.exceptions import ConnectionError
from sqlalchemy import select, func
from app.config import settings
from app.db import SessionLocal, now
from app.models import Shop, User, Order, Coupon, CacheDeleteTask
from app.services import redis_client, get_shop, claim_coupon
from app.cache_tasks import enqueue_cache_delete, attempt_cache_delete, retry_cache_deletes
from app.claim_limits import check_claim_limit


@pytest.fixture
def merchant(client):
    auth=client.post('/auth/login',json={'username':'admin','password':settings().demo_password}).json()
    name='limit_m_'+secrets.token_hex(4);password='Test_only_Password123'
    result=client.post('/admin/merchants',headers={'Authorization':'Bearer '+auth['access_token']},
                       json={'username':name,'password':password,'shop_id':12})
    assert result.status_code==201
    token=client.post('/auth/login',json={'username':name,'password':password}).json()['access_token']
    return {'Authorization':'Bearer '+token}


def make_coupon(db,stock=2):
    c=Coupon(shop_id=12,title='自编门店免费测试券',stock=stock,starts_at=now()-timedelta(days=1),ends_at=now()+timedelta(days=1))
    db.add(c);db.commit();return c


def test_shop_failure_stale_retry_before_ttl(client,merchant,db,monkeypatch):
    client.patch('/merchant/shops/12',headers=merchant,json={'hours':'09:00–21:00'})
    key=f'{settings().cache_prefix}:12';redis_client().delete(key)
    assert client.get('/shop/12').json()['hours']=='09:00–21:00'
    before=redis_client().pttl(key)
    class BrokenDelete:
        def delete(self,*args):raise ConnectionError('explicit test-only first DELETE failure')
    with monkeypatch.context() as m:
        m.setattr('app.cache_tasks.redis_client',lambda:BrokenDelete())
        response=client.patch('/merchant/shops/12',headers=merchant,json={'hours':'09:00–22:00'})
    assert response.status_code==200
    task=response.json()['cache_task'];assert task['state']=='pending' and task['attempts']==1
    db.rollback();assert db.get(Shop,12).hours=='09:00–22:00'
    stale=client.get('/shop/12');assert stale.json()['hours']=='09:00–21:00' and stale.headers['X-Cache']=='hit'
    # Close/reopen sessions; persisted due state is consumed through the same worker function.
    time.sleep(settings().cache_delete_retry_seconds+.2);retry_cache_deletes()
    assert not redis_client().exists(key) and before>settings().cache_delete_retry_seconds*1000
    assert client.get('/shop/12').json()['hours']=='09:00–22:00'
    done=attempt_cache_delete(task['id']);assert done['state']=='completed' and done['attempts']==2
    # Replaying a completed task must not delete a newly rebuilt good cache.
    assert redis_client().exists(key)


def test_shop_and_task_rollback_together(client,merchant,db):
    # Force the existing unique(name, branch) constraint to fail.
    other=db.get(Shop,18);before=db.get(Shop,12).hours
    count=db.scalar(select(func.count()).select_from(CacheDeleteTask));db.rollback()
    r=client.patch('/merchant/shops/12',headers=merchant,json={'name':other.name,'branch':other.branch,'hours':'bad'})
    assert r.status_code==409
    db.rollback();assert db.get(Shop,12).hours==before
    assert db.scalar(select(func.count()).select_from(CacheDeleteTask))==count


def test_pending_task_without_immediate_attempt_survives(db):
    # Models process death immediately after MySQL commit and before post-commit DELETE.
    task=enqueue_cache_delete(db,12);db.commit();tid=task.id;key=task.cache_key
    redis_client().setex(key,60,'old')
    retry_cache_deletes()
    db.rollback();db.expire_all()
    row=db.get(CacheDeleteTask,tid)
    assert row.state=='completed' and row.attempts==1 and not redis_client().exists(key)


def test_cache_task_ownership(client,merchant):
    r=client.get('/merchant/cache-tasks',headers=merchant)
    assert r.status_code==200 and all(t['shop_id']==12 for t in r.json()['items'])
    assert client.get('/merchant/cache-tasks').status_code==401


def test_limit_no_mutations_other_user_and_window(client,alice,db,monkeypatch):
    monkeypatch.setattr(settings(),'claim_rate_limit',1);monkeypatch.setattr(settings(),'claim_rate_window_seconds',1)
    first=make_coupon(db);second=make_coupon(db)
    assert client.post(f'/coupons/{first.id}/claim',headers=alice,json={'shop_id':12}).status_code==201
    blocked=client.post(f'/coupons/{second.id}/claim',headers=alice,json={'shop_id':12})
    assert blocked.status_code==429 and int(blocked.headers['Retry-After'])>=1
    db.rollback();db.refresh(second);assert second.stock==2
    assert db.scalar(select(func.count()).select_from(Order).where(Order.coupon_id==second.id))==0
    # Original order replay bypasses a full bucket.
    replay=client.post(f'/coupons/{first.id}/claim',headers=alice,json={'shop_id':12})
    assert replay.status_code==200 and replay.json()['replayed']
    bob=client.post('/auth/login',json={'username':'bob','password':settings().demo_password}).json()
    assert client.post(f'/coupons/{second.id}/claim',headers={'Authorization':'Bearer '+bob['access_token']},json={'shop_id':12}).status_code==201
    time.sleep(1.1)
    assert client.post(f'/coupons/{second.id}/claim',headers=alice,json={'shop_id':12}).status_code==201


def test_limiter_atomic_across_connections(monkeypatch):
    monkeypatch.setattr(settings(),'claim_rate_limit',3)
    uid=999991;redis_client().delete(f'{settings().claim_rate_prefix}:{uid}')
    def attempt(_):
        try:check_claim_limit(uid);return 200
        except HTTPException as e:return e.status_code
    with ThreadPoolExecutor(max_workers=10) as pool:results=list(pool.map(attempt,range(10)))
    assert results.count(200)==3 and results.count(429)==7
    assert redis_client().ttl(f'{settings().claim_rate_prefix}:{uid}')>0


def test_redis_failure_continues_mysql(client,alice,db,monkeypatch):
    class Offline:
        def eval(self,*args):raise ConnectionError('test-only Redis outage')
    monkeypatch.setattr('app.claim_limits.redis_client',lambda:Offline())
    c=make_coupon(db,1)
    r=client.post(f'/coupons/{c.id}/claim',headers=alice,json={'shop_id':12})
    assert r.status_code==201
    db.rollback();db.refresh(c);assert c.stock==0
    assert client.post(f'/coupons/{c.id}/claim',headers=alice,json={'shop_id':12}).json()['order']['id']==r.json()['order']['id']


def test_identity_cannot_override_bucket(client,alice,db):
    c=make_coupon(db)
    assert client.post(f'/coupons/{c.id}/claim',headers=alice,json={'shop_id':12,'user_id':2}).status_code==422
    assert client.post(f'/coupons/{c.id}/claim',json={'shop_id':12}).status_code==401


def test_delayed_old_cache_fill_cannot_follow_update(db,monkeypatch):
    key=f'{settings().cache_prefix}:12';real=redis_client();real.delete(key)
    entered=threading.Event();release=threading.Event();committed=threading.Event()
    class DelayedFill:
        def get(self,k):return real.get(k)
        def setex(self,*args):
            entered.set();assert release.wait(5);return real.setex(*args)
    monkeypatch.setattr('app.services.redis_client',lambda:DelayedFill())
    def read():
        with SessionLocal() as session:return get_shop(session,12)
    def update():
        with SessionLocal() as session:
            shop=session.get(Shop,12,with_for_update=True);shop.hours='09:00–22:00'
            task=enqueue_cache_delete(session,12);session.commit();committed.set()
            return attempt_cache_delete(task.id)
    with ThreadPoolExecutor(max_workers=2) as pool:
        reader=pool.submit(read);assert entered.wait(5)
        writer=pool.submit(update)
        try:assert not committed.wait(.2)
        finally:release.set()
        reader.result(timeout=5);assert writer.result(timeout=5)['state']=='completed'
    assert not real.exists(key)


def test_repeated_pending_delete_of_missing_key(db):
    task=enqueue_cache_delete(db,12);task.attempts=1;db.commit()
    redis_client().delete(task.cache_key)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(attempt_cache_delete,[task.id,task.id]))
    assert all(r['state']=='completed' and r['attempts']==2 for r in results)
