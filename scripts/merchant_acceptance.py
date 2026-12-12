"""Real Vue/browser + TCP HTTP + MySQL acceptance; never records credentials/vouchers."""
import asyncio
import json
import os
import secrets
import time
from datetime import timedelta
from pathlib import Path
import httpx
from playwright.async_api import async_playwright, expect
from sqlalchemy import select, func, text
from app.config import settings
from app.db import SessionLocal, now
from app.models import Coupon, Order, NotificationEvent, Notification
from app.services import order_dict

BASE = os.environ.get('ACCEPTANCE_API_URL', 'http://127.0.0.1:18012')
WEB = os.environ.get('ACCEPTANCE_WEB_URL', 'http://127.0.0.1:15173')
SHOP = int(os.environ.get('ACCEPTANCE_SHOP_ID', '12'))
FOREIGN_SHOP = int(os.environ.get('ACCEPTANCE_FOREIGN_SHOP_ID', '18'))
EVIDENCE = Path(os.environ.get('ACCEPTANCE_EVIDENCE_DIR', 'evidence'))


def snapshot(coupon_id):
    with SessionLocal() as db:
        coupon=db.get(Coupon,coupon_id)
        orders=list(db.scalars(select(Order).where(Order.coupon_id==coupon_id)))
        return {'coupon_id':coupon_id,'stock':coupon.stock,'publication_status':coupon.publication_status,
                'orders':[order_dict(o) for o in orders],
                'event_count':db.scalar(select(func.count()).select_from(NotificationEvent).join(Order).where(Order.coupon_id==coupon_id)),
                'notification_count':db.scalar(select(func.count()).select_from(Notification).join(Order).where(Order.coupon_id==coupon_id))}


def coupon_body(title):
    return {'title':title,'quantity':1,'starts_at':(now()-timedelta(minutes=5)).isoformat()+'Z',
            'ends_at':(now()+timedelta(days=1)).isoformat()+'Z',
            'use_starts_at':(now()-timedelta(minutes=5)).isoformat()+'Z',
            'use_ends_at':(now()+timedelta(days=7)).isoformat()+'Z'}


async def main():
    EVIDENCE.mkdir(parents=True,exist_ok=True)
    batch=secrets.token_hex(5)
    password=secrets.token_urlsafe(18)
    names={'merchant':'merchant_'+batch,'first':'first_'+batch,'second':'second_'+batch}
    admin_name=os.environ.get('ACCEPTANCE_ADMIN_USERNAME','admin')
    admin_password=os.environ.get('ACCEPTANCE_ADMIN_PASSWORD') or settings().demo_password
    private=Path('runtime/private');private.mkdir(parents=True,exist_ok=True)
    (private/'latest-acceptance-access.json').write_text(json.dumps({'accounts':names,'password':password}),encoding='utf-8')
    errors=[];responses=[];credentials=[];report={'batch':batch,'database':'real MySQL','browser':'real Microsoft Edge / Playwright','mocks':False}
    async with httpx.AsyncClient(base_url=BASE,trust_env=False,timeout=15) as http:
        async with async_playwright() as p:
            edge=Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
            browser=await p.chromium.launch(executable_path=str(edge) if edge.exists() else None,headless=True)
            async def new_page():
                context=await browser.new_context(viewport={'width':1440,'height':1000})
                page=await context.new_page()
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('response',lambda response:responses.append({'method':response.request.method,
                    'path':response.url.split('/api')[-1].split('?')[0],'status':response.status,
                    'request_id':response.headers.get('x-request-id')}) if '/api/' in response.url else None)
                await page.goto(WEB)
                return page
            async def signin(page,name,pwd,register=False):
                await page.get_by_role('button',name='登录',exact=True).click()
                if register:await page.get_by_role('button',name='去注册',exact=True).click()
                await page.get_by_label('账号',exact=True).fill(name)
                await page.get_by_label('密码',exact=True).fill(pwd)
                await page.get_by_role('button',name='注册并登录 ↗' if register else '登录 ↗',exact=True).click()
                await expect(page.get_by_role('button',name=name+' · 退出',exact=True)).to_be_visible()
                token=await page.evaluate("sessionStorage.getItem('citylive-token')")
                credentials.append(token)
                return {'Authorization':'Bearer '+token}

            admin=await new_page();admin_auth=await signin(admin,admin_name,admin_password)
            await admin.get_by_role('button',name='管理后台',exact=False).click()
            await admin.get_by_label('商家账号',exact=True).fill(names['merchant'])
            await admin.get_by_label('商家初始密码',exact=True).fill(password)
            await admin.get_by_label('绑定门店编号',exact=True).fill(str(SHOP))
            async with admin.expect_response(lambda r:r.url.endswith('/admin/merchants') and r.request.method=='POST') as pending:
                await admin.get_by_role('button',name='开通商家',exact=True).click()
            response=await pending.value;assert response.status==201
            identity=await response.json();report['merchant_created']=identity
            await expect(admin.get_by_label('商家初始密码',exact=True)).to_have_value('')
            await expect(admin.locator('.workspace')).to_have_attribute('aria-busy','false')
            await admin.screenshot(path=str(EVIDENCE/'lifecycle-admin.png'),full_page=True)

            merchant=await new_page();merchant_auth=await signin(merchant,names['merchant'],password)
            await merchant.get_by_role('button',name='商家后台',exact=False).click()
            await expect(merchant.get_by_test_id('merchant-coupon-form')).to_be_visible()
            await merchant.get_by_role('button',name='保存门店资料',exact=True).click()
            await expect(merchant.get_by_role('status')).to_contain_text('门店资料已保存')
            title='自编门店免费券·网页发券到核销-'+batch
            await merchant.get_by_label('券名称',exact=True).fill(title)
            await merchant.get_by_label('发放总量',exact=True).fill('1')
            async with merchant.expect_response(lambda r:r.url.endswith('/merchant/coupons') and r.request.method=='POST') as pending:
                await merchant.get_by_role('button',name='保存券草稿',exact=True).click()
            response=await pending.value;assert response.status==201
            created=await response.json();cid=created['id'];report['coupon_created']=created
            card=merchant.get_by_test_id('merchant-coupon-'+str(cid))
            async with merchant.expect_response(lambda r:r.url.endswith(f'/merchant/coupons/{cid}/publish')) as pending:
                await card.get_by_role('button',name='发布',exact=True).click()
            assert (await pending.value).status==200
            await expect(card).to_contain_text('已发布')
            await expect(merchant.locator('.workspace')).to_have_attribute('aria-busy','false')
            await merchant.screenshot(path=str(EVIDENCE/'lifecycle-published.png'),full_page=True)

            pages={};auth={}
            for key in ('first','second'):
                page=await new_page();pages[key]=page;auth[key]=await signin(page,names[key],password,True)
                await page.get_by_label('搜索商家').fill(str(SHOP))
                await page.get_by_role('button',name='搜索好店 ↗').click()
                await expect(page.get_by_test_id('shop-'+str(SHOP))).to_be_visible()
                await page.get_by_test_id('shop-'+str(SHOP)).click()
                await expect(page.get_by_test_id('coupon-'+str(cid))).to_be_visible()
            before=snapshot(cid)
            async def click_claim(key):
                page=pages[key]
                async with page.expect_response(lambda r:r.url.endswith(f'/coupons/{cid}/claim')) as pending:
                    await page.get_by_test_id('coupon-'+str(cid)).get_by_role('button',name='立即领取',exact=True).click()
                response=await pending.value
                return {'user':key,'status':response.status,'json':await response.json(),
                        'request_id':response.headers.get('x-request-id')}
            race=await asyncio.gather(click_claim('first'),click_claim('second'))
            assert sorted(r['status'] for r in race)==[201,409],race
            after=snapshot(cid)
            assert before['stock']==1 and after['stock']==0 and len(after['orders'])==1
            report['browser_race']={'before':before,'responses':race,'after':after}
            winner=next(r for r in race if r['status']==201);key=winner['user'];oid=winner['json']['order']['id']
            winner_page=pages[key]
            await expect(winner_page.get_by_test_id('coupon-'+str(cid)).get_by_role('button',name='已领取',exact=True)).to_be_visible()
            await winner_page.screenshot(path=str(EVIDENCE/'lifecycle-winner.png'),full_page=True)
            await winner_page.get_by_role('button',name='我的券包').click()
            order_row=winner_page.locator('.order-row').filter(has_text='优惠券 '+str(cid))
            await order_row.get_by_role('button',name='查看核销凭证').click()
            voucher=order_row.locator('.voucher-code');await expect(voucher).to_be_visible()
            code=await voucher.input_value();credentials.append(code)
            await winner_page.screenshot(path=str(EVIDENCE/'lifecycle-voucher-masked.png'),full_page=True,mask=[voucher])
            # Withdraw before redemption to verify that already claimed vouchers remain usable.
            async with merchant.expect_response(lambda r:r.url.endswith(f'/merchant/coupons/{cid}/withdraw')) as pending:
                await card.get_by_role('button',name='下架',exact=True).click()
            assert (await pending.value).status==200
            await merchant.get_by_label('核销凭证',exact=True).fill(code)
            async with merchant.expect_response(lambda r:r.url.endswith('/merchant/redeem')) as pending:
                await merchant.get_by_role('button',name='确认核销',exact=True).click()
            response=await pending.value;assert response.status==200
            report['browser_redemption']={'status':response.status,'json':await response.json(),'database':snapshot(cid)}
            await expect(merchant.get_by_label('核销凭证',exact=True)).to_have_value('')
            await expect(merchant.locator('.workspace')).to_have_attribute('aria-busy','false')
            await merchant.screenshot(path=str(EVIDENCE/'lifecycle-redeemed.png'),full_page=True)
            await winner_page.get_by_role('button',name='刷新券包').click()
            await expect(order_row).to_contain_text('已核销')

            duplicate=await http.post('/auth/register',json={'username':names[key],'password':password})
            replay=await http.post(f'/coupons/{cid}/claim',headers=auth[key],json={'shop_id':SHOP})
            duplicate_redeem=await http.post('/merchant/redeem',headers=merchant_auth,json={'code':code})
            foreign_order=await http.get(f'/orders/{oid}',headers=auth['second' if key=='first' else 'first'])
            foreign_shop=await http.patch(f'/merchant/shops/{FOREIGN_SHOP}',headers=merchant_auth,json={'hours':'forbidden'})
            report['rejections']={'duplicate_register':duplicate.status_code,'replayed_claim':replay.status_code,
                                  'duplicate_redeem':duplicate_redeem.status_code,'other_user_order':foreign_order.status_code,
                                  'foreign_shop_management':foreign_shop.status_code}
            assert report['rejections']=={'duplicate_register':409,'replayed_claim':200,'duplicate_redeem':409,'other_user_order':404,'foreign_shop_management':403}
            assert replay.json()['order']['id']==oid and snapshot(cid)['stock']==0

            # Two independent TCP clients race a fresh last-one coupon, then its redemption.
            created=await http.post('/merchant/coupons',headers=merchant_auth,json=coupon_body('HTTP并发发券-'+batch));assert created.status_code==201
            rid=created.json()['id'];assert (await http.post(f'/merchant/coupons/{rid}/publish',headers=merchant_auth)).status_code==200
            async def tcp_race(path,bodies,headers):
                gate=asyncio.Event()
                async def request(index):
                    async with httpx.AsyncClient(base_url=BASE,trust_env=False,timeout=15) as independent:
                        await gate.wait()
                        response=await independent.post(path,json=bodies[index],headers=headers[index])
                        return {'index':index,'status':response.status_code,'json':response.json(),
                                'request_id':response.headers.get('x-request-id')}
                tasks=[asyncio.create_task(request(i)) for i in range(2)]
                gate.set()
                return await asyncio.gather(*tasks)
            before=snapshot(rid)
            claim_results=await tcp_race(f'/coupons/{rid}/claim',[{'shop_id':SHOP}]*2,[auth['first'],auth['second']])
            assert sorted(r['status'] for r in claim_results)==[201,409]
            won=next(r for r in claim_results if r['status']==201)
            won_auth=auth['first' if won['index']==0 else 'second'];rid_order=won['json']['order']['id']
            response=await http.get(f'/orders/{rid_order}/voucher',headers=won_auth);assert response.status_code==200
            code2=response.json()['code'];credentials.append(code2)
            redeem_results=await tcp_race('/merchant/redeem',[{'code':code2}]*2,[merchant_auth]*2)
            assert sorted(r['status'] for r in redeem_results)==[200,409]
            report['tcp_concurrency']={'before':before,'claim_responses':claim_results,'redeem_responses':redeem_results,'after':snapshot(rid)}

            await winner_page.get_by_role('button',name='站内通知').click()
            for _ in range(40):
                await winner_page.get_by_role('button',name='刷新通知',exact=True).click()
                if await winner_page.locator('.order-row').filter(has_text=title).count():break
                await asyncio.sleep(.3)
            await expect(winner_page.locator('.order-row').filter(has_text=title)).to_be_visible()
            await winner_page.set_viewport_size({'width':390,'height':844})
            assert not await winner_page.evaluate('document.documentElement.scrollWidth>window.innerWidth')
            await winner_page.screenshot(path=str(EVIDENCE/'lifecycle-mobile.png'),full_page=True)
            # Verify browser logout also revokes the token at the backend.
            await winner_page.get_by_role('button',name=names[key]+' · 退出',exact=True).click()
            await expect(winner_page.get_by_role('button',name='登录',exact=True)).to_be_visible()
            assert (await http.get('/auth/me',headers=auth[key])).status_code==401
            await browser.close()
        assert not errors,errors
        report['requests']=responses
        report['page_errors']=errors
        report['notification_after']=snapshot(cid)
        log=Path('runtime/events.jsonl').read_text(encoding='utf-8')
        assert all(secret not in log for secret in credentials+[password,admin_password]),'Sensitive value present in application logs'
        report['sensitive_log_audit']='passwords, session tokens and voucher codes absent'
        report['checked_at_utc']=now().isoformat()+'Z'
        report['passed']=True
        (EVIDENCE/'merchant-lifecycle.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print('PASS: actual browser registration, admin onboarding, merchant publication, two-user last-one race, withdrawal, redemption, notification and logout; TCP claim/redemption races also passed.')


if __name__=='__main__':
    asyncio.run(main())
