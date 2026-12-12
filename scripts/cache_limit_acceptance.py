"""Real TCP HTTP/Vue + MySQL/Redis acceptance, with an explicit fault gateway.

Stop this project's normal worker first, then run this module and restart it.
No database reset, no production fault flags, no credentials in evidence.
"""
import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from datetime import timedelta
import httpx
from playwright.async_api import async_playwright, expect
from sqlalchemy import select, func, text
from app.config import settings
from app.db import SessionLocal, now
from app.models import Shop, Coupon, Order, CacheDeleteTask, Notification, NotificationEvent
from app.cache_tasks import attempt_cache_delete
from app.services import redis_client, claim_coupon
from scripts.redis_fault_proxy import FaultProxy

OUT=Path('evidence/cache-limit');OUT.mkdir(parents=True,exist_ok=True)
ROOT=Path.cwd();PROCS=[];HANDLES=[]


def port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]


def spawn(name,args,env):
    log=open(ROOT/'runtime/logs'/('cache-limit-'+name+'.log'),'w',encoding='utf-8');HANDLES.append(log)
    proc=subprocess.Popen(args,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,
                          creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    PROCS.append(proc);return proc


def stop(proc):
    if proc.poll() is None:
        if os.name=='nt':
            subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW,check=False)
        else:proc.terminate()
        proc.wait(timeout=10)


async def wait_http(url):
    async with httpx.AsyncClient(trust_env=False,timeout=2) as c:
        for _ in range(100):
            try:
                if (await c.get(url)).status_code==200:return
            except httpx.HTTPError:pass
            await asyncio.sleep(.2)
    raise RuntimeError('Acceptance process did not become ready: '+url)


def snap(cid):
    with SessionLocal() as db:
        c=db.get(Coupon,cid)
        rows=list(db.scalars(select(Order).where(Order.coupon_id==cid)))
        return {'coupon_id':cid,'stock':c.stock,'orders':[{'id':o.id,'user_id':o.user_id,'status':o.status} for o in rows],
                'notifications':db.scalar(select(func.count()).select_from(Notification).join(Order).where(Order.coupon_id==cid))}


def task(tid):
    with SessionLocal() as db:
        row=db.get(CacheDeleteTask,tid)
        return {'id':row.id,'state':row.state,'attempts':row.attempts,'last_error':row.last_error,
                'next_attempt_at':str(row.next_attempt_at),'completed_at':str(row.completed_at)}


async def until_done(tid):
    for _ in range(120):
        data=task(tid)
        if data['state']=='completed':return data
        await asyncio.sleep(.1)
    raise AssertionError('Task did not recover')


async def main():
    batch=secrets.token_hex(5);password=secrets.token_urlsafe(18)
    proxy=FaultProxy(settings().redis_url);threading.Thread(target=proxy.serve_forever,daemon=True).start()
    api_port,web_port=port(),port();base=f'http://127.0.0.1:{api_port}';web=f'http://127.0.0.1:{web_port}'
    env=os.environ.copy();env.update(REDIS_URL=f'redis://127.0.0.1:{proxy.server_address[1]}/0',
        CLAIM_RATE_LIMIT='2',CLAIM_RATE_WINDOW_SECONDS='4',CLAIM_RATE_PREFIX='citylive:accept:claim:'+batch,
        CACHE_DELETE_RETRY_SECONDS='4',PYTHONIOENCODING='utf-8',API_PROXY_TARGET=base)
    report={'date':'2026-12-03','data':'自编演示门店 / 免费券，无支付',
        'dependencies':'real MySQL and Redis; TCP gateway deliberately rejects selected Redis commands',
        'rate_config':{'limit':2,'window_seconds':4},'cache_ttl_seconds':settings().cache_ttl,'checks':{}}
    checks=report['checks']
    def start_worker():return spawn('worker-'+secrets.token_hex(2),[sys.executable,'-m','app.worker'],env)
    try:
        spawn('api',[sys.executable,'-m','uvicorn','app.api:app','--host','127.0.0.1','--port',str(api_port)],env)
        spawn('web',['node','frontend/node_modules/vite/bin/vite.js','frontend','--host','127.0.0.1','--port',str(web_port),'--strictPort'],env)
        await wait_http(base+'/health/ready');await wait_http(web)
        async with httpx.AsyncClient(base_url=base,trust_env=False,timeout=15) as http:
            async def req(method,path,auth=None,body=None):
                r=await http.request(method,path,headers=auth,json=body)
                if r.status_code>=500:raise AssertionError((path,r.status_code,r.text))
                return r
            async def login(name,pwd):
                r=await req('POST','/auth/login',body={'username':name,'password':pwd});assert r.status_code==200
                return {'Authorization':'Bearer '+r.json()['access_token']}
            admin=await login('admin',settings().demo_password)
            name='cache_m_'+batch
            r=await req('POST','/admin/merchants',admin,{'username':name,'password':password,'shop_id':12});assert r.status_code==201
            merchant=await login(name,password)
            users=[]
            for suffix in ['a','b']:
                username='cache_'+batch+suffix
                r=await req('POST','/auth/register',body={'username':username,'password':password});assert r.status_code==201
                users.append((r.json()['id'],await login(username,password)))
            # Known initial value, cache miss then hit with a real Redis key.
            assert (await req('PATCH','/merchant/shops/12',merchant,{'hours':'09:00–21:00'})).status_code==200
            key=f'{settings().cache_prefix}:12'
            redis_client().delete(key)
            old=await req('GET','/shop/12');assert old.headers['X-Cache']=='miss'
            ttl=redis_client().pttl(key)
            async with async_playwright() as p:
                browser=await p.chromium.launch(executable_path='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',headless=True)
                context=await browser.new_context(viewport={'width':1440,'height':1080})
                page=await context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                await page.goto(web)
                await page.get_by_role('button',name='登录',exact=True).click()
                await page.get_by_label('账号',exact=True).fill(name);await page.get_by_label('密码',exact=True).fill(password)
                await page.get_by_role('button',name='登录 ↗',exact=True).click()
                await page.get_by_role('button',name='商家后台',exact=False).click()
                await expect(page.get_by_label('门店名称')).to_be_visible()
                await page.get_by_label('营业时间',exact=True).fill('09:00–22:00')
                proxy.remaining_deletes=1;start=time.monotonic()
                async with page.expect_response(lambda r:'/merchant/shops/12' in r.url and r.request.method=='PATCH') as pending:
                    await page.get_by_role('button',name='保存门店资料',exact=True).click()
                updated=await (await pending.value).json();tid=updated['cache_task']['id']
                assert updated['cache']=='retry_pending' and proxy.remaining_deletes==0
                stale=await req('GET','/shop/12')
                with SessionLocal() as db:db_hours=db.get(Shop,12).hours
                assert db_hours=='09:00–22:00' and stale.json()['hours']=='09:00–21:00'
                assert json.loads(redis_client().get(key))['hours']=='09:00–21:00'
                await expect(page.get_by_role('status')).to_contain_text('缓存删除待后台重试')
                await page.screenshot(path=str(OUT/'cache-pending.png'),full_page=True)
                checks['first_delete_failure']={'old_http':old.json(),'patch_http':updated,'stale_http':stale.json(),
                    'stale_x_cache':stale.headers['X-Cache'],'db_hours':db_hours,'redis_pttl':redis_client().pttl(key)}
                worker=start_worker();done=await until_done(tid)
                elapsed=round(time.monotonic()-start,3)
                assert elapsed*1000<ttl and not redis_client().exists(key)
                fresh=await req('GET','/shop/12');assert fresh.json()['hours']=='09:00–22:00' and fresh.headers['X-Cache']=='miss'
                repeated=attempt_cache_delete(tid);assert repeated['attempts']==2 and redis_client().exists(key)
                checks['background_recovery']={'elapsed_seconds':elapsed,'original_pttl_ms':ttl,'task':done,
                    'fresh_http':fresh.json(),'fresh_x_cache':fresh.headers['X-Cache'],'completed_replay_no_new_attempt':True}
                await page.get_by_role('button',name='刷新缓存任务',exact=True).click()
                await expect(page.get_by_test_id('cache-task-'+tid)).to_contain_text('已完成')
                await page.screenshot(path=str(OUT/'cache-completed.png'),full_page=True)
                # Restart a real subprocess with a committed pending task. No in-memory queue survives.
                old_pid=worker.pid;stop(worker)
                proxy.remaining_deletes=1
                r=await req('PATCH','/merchant/shops/12',merchant,{'hours':'09:00–22:00'});restart_id=r.json()['cache_task']['id']
                before_restart=task(restart_id);assert before_restart['state']=='pending'
                redis_client().setex(key,settings().cache_ttl,json.dumps(old.json(),ensure_ascii=False))
                worker=start_worker();after_restart=await until_done(restart_id)
                checks['process_restart']={'before':before_restart,'after':after_restart,'stopped_pid':old_pid,
                    'new_pid':worker.pid,'old_key_deleted':not redis_client().exists(key),'whole_process_tree_stopped':True}
                async def create_coupon(title):
                    body={'title':'自编门店免费券-'+title+'-'+batch,'quantity':1,
                        'starts_at':(now()-timedelta(minutes=2)).isoformat()+'Z','ends_at':(now()+timedelta(days=1)).isoformat()+'Z',
                        'use_starts_at':(now()-timedelta(minutes=2)).isoformat()+'Z','use_ends_at':(now()+timedelta(days=2)).isoformat()+'Z'}
                    r=await req('POST','/merchant/coupons',merchant,body);assert r.status_code==201;cid=r.json()['id']
                    assert (await req('POST',f'/merchant/coupons/{cid}/publish',merchant)).status_code==200
                    return cid
                first,blocked=await create_coupon('限流首单'),await create_coupon('限流后另一账号')
                r1=await req('POST',f'/coupons/{first}/claim',users[0][1],{'shop_id':12});assert r1.status_code==201
                r2=await req('POST','/coupons/2147483647/claim',users[0][1],{'shop_id':12});assert r2.status_code==404
                before_block=snap(blocked)
                limited=await req('POST',f'/coupons/{blocked}/claim',users[0][1],{'shop_id':12});assert limited.status_code==429
                assert snap(blocked)==before_block
                replay=await req('POST',f'/coupons/{first}/claim',users[0][1],{'shop_id':12});assert replay.status_code==200 and replay.json()['order']['id']==r1.json()['order']['id']
                other=await req('POST',f'/coupons/{blocked}/claim',users[1][1],{'shop_id':12});assert other.status_code==201
                # Render an actual Vue api() error from a genuine blocked HTTP request.
                user_page=await browser.new_page(viewport={'width':1440,'height':1000})
                await user_page.goto(web)
                await user_page.evaluate('(t)=>sessionStorage.setItem("citylive-token",t)',users[0][1]['Authorization'][7:])
                await user_page.reload()
                result=await user_page.evaluate('''async (cid)=>{const {api}=await import('/src/api.js');try{await api('/coupons/'+cid+'/claim',{method:'POST',token:sessionStorage.getItem('citylive-token'),body:{shop_id:12}})}catch(e){return e.message}}''',blocked)
                assert '429' in result and '秒后重试' in result
                checks['rate_limit']={'responses':[r1.status_code,r2.status_code,limited.status_code],
                    'retry_after':limited.headers['Retry-After'],'error':limited.json(),'before':before_block,'after_rejected':before_block,
                    'other_account_status':other.status_code,'original_order_replay':replay.status_code,'vue_error':result}
                await asyncio.sleep(4.2)
                third=await create_coupon('窗口恢复')
                restored=await req('POST',f'/coupons/{third}/claim',users[0][1],{'shop_id':12});assert restored.status_code==201
                checks['window_recovery']={'status':restored.status_code,'database':snap(third)}
                # Redis transport is deliberately unavailable to this API and worker; real MySQL stays live.
                fourth=await create_coupon('Redis中断补发');proxy.offline=True
                offline=await req('POST',f'/coupons/{fourth}/claim',users[0][1],{'shop_id':12});assert offline.status_code==201
                await asyncio.sleep(2.2)
                outage=snap(fourth);assert outage['stock']==0 and len(outage['orders'])==1 and outage['notifications']==0
                assert (await req('GET','/orders/me',users[0][1])).status_code==200
                with SessionLocal() as db:
                    e=db.scalar(select(NotificationEvent).where(NotificationEvent.order_id==offline.json()['order']['id']))
                    event_before={'state':e.state,'publish_attempts':e.publish_attempts,'last_error':e.last_error}
                proxy.offline=False
                for _ in range(120):
                    recovered=snap(fourth)
                    if recovered['notifications']==1:break
                    await asyncio.sleep(.1)
                assert recovered['notifications']==1
                checks['redis_transport_outage']={'claim_status':offline.status_code,'before_recovery':outage,
                    'event_before':event_before,'after_recovery':recovered,'gateway_commands_rejected':proxy.failures}
                # Rollback after the real inventory UPDATE (explicit test-only Python callback).
                rollback_cid=await create_coupon('建单回滚')
                before=snap(rollback_cid)
                def fail():raise RuntimeError('acceptance-only after decrement')
                with SessionLocal() as db:
                    try:claim_coupon(db,users[0][0],rollback_cid,12,after_decrement=fail)
                    except RuntimeError:pass
                    else:raise AssertionError('Expected injected failure')
                assert snap(rollback_cid)==before
                checks['transaction_rollback']={'injection':'Python callback after real MySQL UPDATE','before':before,'after':snap(rollback_cid)}
                # Real page click, genuine 429, and a visible Vue error (no mocked response).
                ui_cid=await create_coupon('网页限流提示')
                await user_page.reload()
                await user_page.get_by_test_id('shop-12').click()
                await expect(user_page.get_by_test_id('coupon-'+str(ui_cid))).to_be_visible()
                await asyncio.sleep(4.2)
                for _ in range(2):
                    r=await req('POST','/coupons/2147483647/claim',users[0][1],{'shop_id':12})
                    assert r.status_code==404
                ui_before=snap(ui_cid)
                async with user_page.expect_response(lambda r:r.url.endswith(f'/coupons/{ui_cid}/claim')) as pending:
                    await user_page.get_by_test_id('coupon-'+str(ui_cid)).get_by_role('button',name='立即领取',exact=True).click()
                ui_response=await pending.value;assert ui_response.status==429
                await expect(user_page.get_by_role('alert')).to_contain_text('秒后重试')
                await user_page.evaluate('window.scrollTo(0,0)')
                await user_page.screenshot(path=str(OUT/'claim-429.png'),full_page=False)
                assert snap(ui_cid)==ui_before
                checks['web_rate_hint']={'http_status':ui_response.status,'text':await user_page.get_by_role('alert').inner_text(),
                    'before':ui_before,'after':snap(ui_cid)}
                checks['browser_errors']=errors
                assert not errors
                await browser.close()
        report['result']='passed'
    finally:
        for proc in reversed(PROCS):
            stop(proc)
        proxy.shutdown();proxy.server_close()
        for handle in HANDLES:handle.close()
        (OUT/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Cache/claim acceptance passed: '+str(OUT/'acceptance.json'))


if __name__=='__main__':asyncio.run(main())
