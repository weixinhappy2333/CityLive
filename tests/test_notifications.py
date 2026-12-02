import json
import os
import socket
import subprocess
import time
from datetime import timedelta
from pathlib import Path
import pytest
from redis import Redis
from redis.retry import Retry
from redis.backoff import NoBackoff
from sqlalchemy import select, func
from app.config import settings
from app.db import SessionLocal, now
from app.models import Coupon, Order, NotificationEvent, Notification
from app.services import claim_coupon, redis_client
from app.queue import publish_pending, consume_once, deliver_event, recover_published, ensure_group


def claim_for_test(db,cid):
    db.add(Coupon(id=cid,shop_id=12,title='站内通知验收券',stock=1,starts_at=now()-timedelta(days=1),ends_at=now()+timedelta(days=1)))
    db.commit()
    order,_=claim_coupon(db,1,cid,12)
    row=db.scalar(select(NotificationEvent).where(NotificationEvent.order_id==order['id']))
    event_id=row.id
    db.rollback() # End repeatable-read snapshot before a separate worker connection writes.
    return order,event_id


def test_order_and_outbox_share_transaction(db):
    order,event_id=claim_for_test(db,9201)
    assert db.get(NotificationEvent,event_id).state=='queued'
    assert db.scalar(select(func.count()).select_from(Notification).where(Notification.event_id==event_id))==0
    db.rollback()
    publish_pending()
    results=consume_once(block=20)
    assert any(r['event_id']==event_id and r['state']=='completed' for r in results)
    db.rollback()
    assert db.get(NotificationEvent,event_id).state=='completed'
    note=db.scalar(select(Notification).where(Notification.event_id==event_id))
    assert note.order_id==order['id'] and note.user_id==1


def test_duplicate_stream_message_creates_one_notification(db):
    order,event_id=claim_for_test(db,9202)
    publish_pending();consume_once(block=20)
    redis_client().xadd(settings().stream_name,{'event_id':event_id})
    redis_client().xadd(settings().stream_name,{'event_id':event_id})
    assert len(consume_once(block=20))>=2
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Notification).where(Notification.event_id==event_id))==1
    assert db.get(NotificationEvent,event_id).delivery_attempts==1


def test_failed_notification_insert_rolls_back_and_retries(db):
    order,event_id=claim_for_test(db,9203)
    def fail():raise RuntimeError('injected notification INSERT failure')
    assert deliver_event(event_id,before_insert=fail)=='queued'
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Notification).where(Notification.event_id==event_id))==0
    assert db.get(Order,order['id']) is not None
    assert deliver_event(event_id)=='completed'
    db.rollback()
    assert db.get(NotificationEvent,event_id).delivery_attempts==2


def test_finite_delivery_retries_and_admin_retry(client,db):
    _,event_id=claim_for_test(db,9204)
    def fail():raise RuntimeError('persistent injected failure')
    for _ in range(settings().max_delivery_attempts):deliver_event(event_id,before_insert=fail)
    db.rollback();assert db.get(NotificationEvent,event_id).state=='failed'
    login=client.post('/auth/login',json={'username':'admin','password':settings().demo_password}).json()
    response=client.post('/admin/events/'+event_id+'/retry',headers={'Authorization':'Bearer '+login['access_token']})
    assert response.status_code==200 and response.json()['state']=='queued'
    assert deliver_event(event_id)=='completed'


def test_republish_after_redis_message_loss(db):
    _,event_id=claim_for_test(db,9205)
    row=db.get(NotificationEvent,event_id)
    row.state='published';row.published_at=now()-timedelta(seconds=settings().redelivery_seconds+1);db.commit()
    assert recover_published()>=1
    publish_pending();consume_once(block=20);db.rollback();db.expire_all()
    assert db.get(NotificationEvent,event_id).state=='completed'


def test_notification_owner_and_read_flag(client,alice,db):
    _,event_id=claim_for_test(db,9206);deliver_event(event_id);db.rollback()
    row=db.scalar(select(Notification).where(Notification.event_id==event_id))
    bob=client.post('/auth/login',json={'username':'bob','password':settings().demo_password}).json()
    bob_headers={'Authorization':'Bearer '+bob['access_token']}
    assert client.post(f'/notifications/{row.id}/read',headers=bob_headers).status_code==404
    assert all(n['event_id']!=event_id for n in client.get('/notifications/me',headers=bob_headers).json()['items'])
    assert client.post(f'/notifications/{row.id}/read',headers=alice).json()['read_at'] is not None
    assert client.get('/notifications/me').status_code==401


def test_real_redis_stop_and_restart_keeps_order_and_repairs_notification(db,monkeypatch,tmp_path):
    # Own a dedicated Redis process; never stop the user's existing Redis service.
    redis_exe=Path(os.environ.get('REDIS_SERVER_EXE',''))
    if not redis_exe.is_file():
        redis_exe=Path(__file__).resolve().parents[3]/'work/runtime/redis/redis-server.exe'
    if not redis_exe.is_file():
        import shutil
        binary=shutil.which('redis-server')
        if not binary:pytest.skip('Set REDIS_SERVER_EXE to run actual process interruption test')
        redis_exe=Path(binary)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    config=tmp_path/'redis.conf'
    config.write_text(f'bind 127.0.0.1\nport {port}\nsave ""\nappendonly yes\ndir "{tmp_path.as_posix()}"\n',encoding='utf-8')
    processes=[]
    def start():
        proc=subprocess.Popen([str(redis_exe),str(config)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        processes.append(proc)
        r=Redis(host='127.0.0.1',port=port,decode_responses=True,socket_connect_timeout=.15,socket_timeout=.2,
                retry=Retry(NoBackoff(),0))
        for _ in range(50):
            try:
                if r.ping():return r
            except Exception:time.sleep(.05)
        raise AssertionError('Owned Redis did not start')
    original_url=settings().redis_url
    r=start()
    monkeypatch.setattr(settings(),'redis_url',f'redis://127.0.0.1:{port}/0')
    try:
        processes[-1].terminate()
        processes[-1].wait(timeout=10)
        order,event_id=claim_for_test(db,9207)
        assert db.get(Order,order['id']) is not None
        assert publish_pending(r)==0
        db.rollback();row=db.get(NotificationEvent,event_id)
        assert row.state=='queued' and row.last_error in {'ConnectionError','TimeoutError'}
        before={'order_id':order['id'],'event_state':row.state,'publish_attempts':row.publish_attempts,
                'stock':db.get(Coupon,9207).stock,'notification_count':db.scalar(select(func.count()).select_from(Notification).where(Notification.event_id==event_id))}
        r=start()
        row.next_attempt_at=now()-timedelta(seconds=1);db.commit()
        publish_pending(r);consume_once(r,block=20);db.rollback();db.expire_all()
        row=db.get(NotificationEvent,event_id)
        after={'order_id':order['id'],'event_state':row.state,'publish_attempts':row.publish_attempts,
               'stock':db.get(Coupon,9207).stock,'notification_count':db.scalar(select(func.count()).select_from(Notification).where(Notification.event_id==event_id))}
        Path('evidence/redis-recovery.json').write_text(json.dumps({'method':'Actual owned Redis process termination then restart',
             'before_recovery':before,'after_recovery':after},ensure_ascii=False,indent=2),encoding='utf-8')
        assert after['event_state']=='completed' and after['notification_count']==1 and after['stock']==0
    finally:
        for proc in processes:
            if proc.poll() is None:proc.terminate();proc.wait(timeout=10)


def test_cache_ttl_expires_in_real_redis(client,monkeypatch):
    monkeypatch.setattr(settings(),'cache_ttl',1)
    key=settings().cache_prefix+':18';redis_client().delete(key)
    assert client.get('/shop/18').headers['X-Cache']=='miss'
    assert 0 < redis_client().pttl(key) <=1000
    assert client.get('/shop/18').headers['X-Cache']=='hit'
    time.sleep(1.1)
    assert client.get('/shop/18').headers['X-Cache']=='miss'
