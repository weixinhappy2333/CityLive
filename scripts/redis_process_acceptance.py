"""Restart only this project's isolated local Redis; keep all MySQL business data.

Requires the normal API/worker started by scripts/start-local.ps1. Test creates
one labeled free coupon and a fresh ordinary account, never resets existing data.
"""
import json
import os
import secrets
import subprocess
import time
from pathlib import Path
from datetime import timedelta
from urllib.parse import urlsplit
import httpx
from redis.exceptions import RedisError
from sqlalchemy import select, func
from app.db import SessionLocal, now
from app.config import settings
from app.models import Coupon, Order, Notification, NotificationEvent
from app.services import redis_client


def snapshot(cid):
    with SessionLocal() as db:
        orders=list(db.scalars(select(Order).where(Order.coupon_id==cid)))
        events=list(db.scalars(select(NotificationEvent).join(Order).where(Order.coupon_id==cid)))
        return {'stock':db.get(Coupon,cid).stock,'orders':[{'id':o.id,'status':o.status} for o in orders],
                'events':[{'id':e.id,'state':e.state,'publish_attempts':e.publish_attempts,'last_error':e.last_error} for e in events],
                'notifications':db.scalar(select(func.count()).select_from(Notification).join(Order).where(Order.coupon_id==cid))}


def main():
    endpoint=urlsplit(settings().redis_url)
    assert endpoint.hostname=='127.0.0.1' and endpoint.port==16379, 'Only the isolated local Redis on 16379 is allowed'
    assert Path('runtime/redis.pid').exists() and Path('runtime/paths.json').exists()
    # Verify that the saved PID really owns the isolated Redis before SHUTDOWN.
    owned_id=int(Path('runtime/redis.pid').read_text().strip())
    check=subprocess.run(['powershell','-NoProfile','-Command',
        f"$p=Get-CimInstance Win32_Process -Filter 'ProcessId={owned_id}'; if($p.CommandLine -like '*redis-server*16379*'){{exit 0}}else{{exit 1}}"],
        capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
    assert check.returncode==0, 'Saved PID is not this project Redis'
    out=Path('evidence/cache-limit/redis-process-recovery.json')
    report={'date':'2026-12-03','fault':'real local redis-server graceful SHUTDOWN SAVE, then restart',
            'data':'自编演示门店免费券','redis_port':16379}
    with httpx.Client(base_url='http://127.0.0.1:18012',trust_env=False,timeout=15) as http:
        batch=secrets.token_hex(5);password=secrets.token_urlsafe(18)
        register=http.post('/auth/register',json={'username':'outage_'+batch,'password':password});assert register.status_code==201
        login=http.post('/auth/login',json={'username':'outage_'+batch,'password':password});assert login.status_code==200
        auth={'Authorization':'Bearer '+login.json()['access_token']}
        with SessionLocal() as db:
            coupon=Coupon(shop_id=12,title='自编门店免费券·真实Redis进程恢复-'+batch,stock=1,
                starts_at=now()-timedelta(days=1),ends_at=now()+timedelta(days=1));db.add(coupon);db.commit();cid=coupon.id
        report['coupon_id']=cid;report['before']=snapshot(cid)
        stopped=False
        try:
            stopped=True
            redis_client().shutdown(save=True)
            try:redis_client().ping()
            except RedisError:pass
            else:raise AssertionError('Redis is still available')
            ready=http.get('/health/ready');assert ready.status_code==503 and ready.json()['business_available']
            claim=http.post(f'/coupons/{cid}/claim',headers=auth,json={'shop_id':12});assert claim.status_code==201
            replay=http.post(f'/coupons/{cid}/claim',headers=auth,json={'shop_id':12});assert replay.status_code==200
            assert replay.json()['order']['id']==claim.json()['order']['id']
            assert http.get('/orders/'+str(claim.json()['order']['id']),headers=auth).status_code==200
            for _ in range(60):
                down=snapshot(cid)
                if down['events'][0]['publish_attempts']>0:break
                time.sleep(.1)
            assert down['stock']==0 and len(down['orders'])==1 and down['notifications']==0
            assert down['events'][0]['state']=='queued' and down['events'][0]['publish_attempts']>0
            report['unavailable']={'health_status':ready.status_code,'health':ready.json(),'claim_status':claim.status_code,
                'request_id':claim.headers['X-Request-ID'],'replay_status':replay.status_code,'database':down}
        finally:
            if stopped:
                # A file avoids inherited pipe handles in detached Windows services
                # keeping communicate() waiting after PowerShell itself has exited.
                with open('runtime/logs/redis-acceptance-restart.log','w',encoding='utf-8') as restart_log:
                    restart=subprocess.run(['powershell','-NoProfile','-ExecutionPolicy','Bypass','-File','scripts/start-local.ps1'],
                        stdout=restart_log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW,timeout=90)
                assert restart.returncode==0,'Local launcher could not restart Redis; inspect runtime/logs'
        for _ in range(150):
            after=snapshot(cid)
            if after['notifications']==1:break
            time.sleep(.2)
        assert after['stock']==0 and len(after['orders'])==1 and after['notifications']==1
        assert http.get('/health/ready').status_code==200
        # Actual duplicate Stream message after recovery must have one MySQL effect.
        redis_client().xadd(settings().stream_name,{'event_id':after['events'][0]['id']})
        time.sleep(2)
        assert snapshot(cid)['notifications']==1
        log=Path('runtime/events.jsonl').read_text(encoding='utf-8')
        records=[json.loads(line) for line in log.splitlines() if line.startswith('{')]
        degraded=[r for r in records if r.get('event')=='claim_rate_degraded' and r.get('request_id')==report['unavailable']['request_id']]
        assert degraded and degraded[0]['error_type'] in {'ConnectionError','TimeoutError'}
        report.update(after_recovery=after,duplicate_notification_count=snapshot(cid)['notifications'],limiter_degraded_log=degraded[0],result='passed')
        out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print('PASS real Redis process outage/restart, MySQL claim/replay, notification recovery and duplicate message: '+str(out))


if __name__=='__main__':main()
