"""Real TCP HTTP acceptance against the running local API and real MySQL.

Creates a fresh, explicitly labeled acceptance coupon in shop 25 per run. It does
not reset demo stock or orders. Run after the API and notification worker start.
"""
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
import httpx
from sqlalchemy import select, func, text
from app.config import settings
from app.db import SessionLocal, now
from app.models import Coupon, Order, NotificationEvent, Notification
from app.services import claim_coupon, redis_client

BASE='http://127.0.0.1:18012'


def snapshot(coupon_id):
    with SessionLocal() as db:
        stock=db.get(Coupon,coupon_id).stock
        orders=list(db.scalars(select(Order).where(Order.coupon_id==coupon_id)))
        return {'stock':stock,'order_count':len(orders),'order_ids':[o.id for o in orders],
            'event_count':db.scalar(select(func.count()).select_from(NotificationEvent).where(NotificationEvent.order_id.in_([o.id for o in orders]))),
            'notification_count':db.scalar(select(func.count()).select_from(Notification).where(Notification.order_id.in_([o.id for o in orders])))}


def main():
    batch=uuid.uuid4().hex[:10]
    report={'run_id':batch,'date_utc':now().isoformat()+'Z','environment':'real HTTP + MySQL + Redis Streams', 'checks':{}}
    checks=report['checks']
    with httpx.Client(base_url=BASE,trust_env=False,timeout=12) as client:
        health=client.get('/health/ready');assert health.status_code==200;checks['health']=health.json()
        for sid in (12,18,999999):
            r=client.get(f'/shop/{sid}');checks[f'shop_{sid}']={'status':r.status_code,'json':r.json()}
        assert checks['shop_12']['json']['name']==checks['shop_18']['json']['name']
        assert checks['shop_12']['json']['id']!=checks['shop_18']['json']['id'] and checks['shop_999999']['status']==404
        auth={}
        for name in ('alice','bob'):
            login=client.post('/auth/login',json={'username':name,'password':settings().demo_password});assert login.status_code==200
            auth[name]={'Authorization':'Bearer '+login.json()['access_token']}
        with SessionLocal() as db:
            concurrency=Coupon(shop_id=25,title=f'验收专用并发券-{batch}',stock=1,starts_at=now()-timedelta(days=1),ends_at=now()+timedelta(days=1))
            rollback=Coupon(shop_id=25,title=f'验收专用回滚券-{batch}',stock=1,starts_at=now()-timedelta(days=1),ends_at=now()+timedelta(days=1))
            db.add_all([concurrency,rollback]);db.commit();cid,rid=concurrency.id,rollback.id
        before=snapshot(cid)
        gate=threading.Barrier(2)
        def race(name):
            with httpx.Client(base_url=BASE,trust_env=False,timeout=12) as independent:
                gate.wait(timeout=5)
                r=independent.post(f'/coupons/{cid}/claim',json={'shop_id':25},headers={**auth[name],'X-Request-ID':f'{batch}-{name}'})
                return {'user':name,'status':r.status_code,'request_id':r.headers.get('X-Request-ID'),'json':r.json()}
        with ThreadPoolExecutor(2) as pool:responses=list(pool.map(race,['alice','bob']))
        after=snapshot(cid)
        assert sorted(r['status'] for r in responses)==[201,409]
        assert before['stock']==1 and before['order_count']==0 and after['stock']==0 and after['order_count']==1 and after['event_count']==1
        checks['http_concurrency']={'coupon_id':cid,'before':before,'responses':responses,'after':after}
        winner=next(r for r in responses if r['status']==201)
        order_id=winner['json']['order']['id'];winner_auth=auth[winner['user']]
        repeated=client.post(f'/coupons/{cid}/claim',json={'shop_id':25},headers=winner_auth)
        assert repeated.status_code==200 and repeated.json()['order']['id']==order_id
        assert repeated.json()['order']==winner['json']['order'], 'Replay must return the same order fields'
        assert snapshot(cid)['stock']==0 and snapshot(cid)['order_count']==1
        checks['retry']={'status':repeated.status_code,'json':repeated.json(),'after':snapshot(cid)}
        foreign=auth['bob' if winner['user']=='alice' else 'alice']
        unauthorized=client.get(f'/orders/{order_id}',headers=foreign)
        checks['permissions']={'other_order_status':unauthorized.status_code,'no_login_status':client.get('/orders/me').status_code,
            'non_admin_status':client.get('/admin/events',headers=winner_auth).status_code}
        assert checks['permissions']=={'other_order_status':404,'no_login_status':401,'non_admin_status':403}
        expired=client.post('/coupons/103/claim',json={'shop_id':12},headers=auth['alice'])
        checks['expired']={'status':expired.status_code,'json':expired.json()};assert expired.status_code==409
        before_rollback=snapshot(rid)
        def insert_failure():raise RuntimeError('acceptance fault after inventory update')
        with SessionLocal() as db:
            try:claim_coupon(db,1,rid,25,after_decrement=insert_failure)
            except RuntimeError:pass
            else:raise AssertionError('Expected injected failure')
        after_rollback=snapshot(rid)
        assert after_rollback==before_rollback
        checks['rollback']={'method':'explicit injected exception after UPDATE, before INSERT','coupon_id':rid,'before':before_rollback,'after':after_rollback}
        redis_client().delete(settings().cache_prefix+':12')
        first=client.get('/shop/12');second=client.get('/shop/12')
        assert first.headers['X-Cache']=='miss' and second.headers['X-Cache']=='hit'
        checks['cache']={'first':first.headers['X-Cache'],'second':second.headers['X-Cache'],'ttl_seconds':redis_client().ttl(settings().cache_prefix+':12')}
        notes=[]
        for _ in range(40):
            notes=client.get('/notifications/me?size=50',headers=winner_auth).json()['items']
            notes=[n for n in notes if n['order_id']==order_id]
            if notes:break
            time.sleep(.3)
        assert len(notes)==1,'Worker did not deliver the notification'
        with SessionLocal() as db:
            ev=db.scalar(select(NotificationEvent).where(NotificationEvent.order_id==order_id))
            eid=ev.id
        redis_client().xadd(settings().stream_name,{'event_id':eid})
        time.sleep(1.6)
        assert snapshot(cid)['notification_count']==1
        checks['notification']={'event_id':eid,'notification':notes[0],'after_duplicate':snapshot(cid)}
        with SessionLocal() as db:
            checks['database']={'version':db.scalar(text('SELECT VERSION()')),'isolation':db.scalar(text('SELECT @@transaction_isolation')),
                 'engines':[dict(r) for r in db.execute(text("SELECT TABLE_NAME,ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME IN ('orders','coupons','notification_events','notifications')")).mappings()]}
    report['passed']=True
    Path('evidence/http-acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('PASS: actual HTTP concurrency, retry, rollback, permissions, cache, notification and duplicate delivery. Evidence: evidence/http-acceptance.json')


if __name__=='__main__':main()
