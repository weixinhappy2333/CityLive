"""Browser clicks use real Vue -> Vite proxy -> API -> DB; no network mocks."""
import json
import time
import uuid
from datetime import timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from app.config import settings
from app.db import SessionLocal, now
from app.models import Coupon


def main():
    Path('evidence').mkdir(exist_ok=True)
    console_errors=[];page_errors=[];requests=[]
    coupon_title='网页闭环验收券-'+uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        item=Coupon(shop_id=12,title=coupon_title,stock=1,starts_at=now()-timedelta(days=1),ends_at=now()+timedelta(days=1))
        db.add(item);db.commit();coupon_id=item.id
    with sync_playwright() as p:
        edge=Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
        browser=p.chromium.launch(executable_path=str(edge) if edge.exists() else None,headless=True)
        page=browser.new_page(viewport={'width':1440,'height':1000},device_scale_factor=1)
        page.on('pageerror',lambda e:page_errors.append(str(e)))
        page.on('console',lambda m:console_errors.append(m.text) if m.type=='error' else None)
        page.on('response',lambda r:requests.append({'method':r.request.method,'path':r.url.split('/api')[-1],
             'status':r.status,'request_id':r.headers.get('x-request-id')}) if '/api/' in r.url and '/auth/' not in r.url else None)
        page.goto('http://127.0.0.1:15173/');expect(page.get_by_test_id('shop-12')).to_be_visible()
        expect(page).to_have_title('CityLive · 商家优惠券与订单服务')
        expect(page.locator('.brand')).to_contain_text('CityLive')
        page.screenshot(path='evidence/browser-home.png',full_page=True)
        page.get_by_role('button',name='登录',exact=True).click()
        page.get_by_label('账号',exact=True).fill('alice');page.get_by_label('密码',exact=True).fill(settings().demo_password)
        page.locator('.login-modal').get_by_role('button',name='登录 ↗').click()
        expect(page.get_by_role('button',name='alice · 退出')).to_be_visible()
        page.get_by_label('搜索商家').fill('12');page.get_by_role('button',name='搜索好店 ↗').click()
        expect(page.locator('.shop-card')).to_have_count(1);page.get_by_test_id('shop-12').click()
        expect(page.get_by_test_id('coupon-103').get_by_role('button',name='已过期')).to_be_disabled()
        coupon=page.get_by_test_id('coupon-'+str(coupon_id))
        expect(coupon).to_be_visible()
        coupon.get_by_role('button',name='立即领取',exact=True).click()
        expect(coupon.get_by_role('button',name='已领取',exact=True)).to_be_disabled()
        page.screenshot(path='evidence/browser-claimed.png',full_page=True)
        page.get_by_role('button',name='我的券包').click();expect(page.locator('.order-row').filter(has_text='优惠券 '+str(coupon_id))).to_be_visible()
        page.screenshot(path='evidence/browser-orders.png',full_page=True)
        page.get_by_role('button',name='站内通知').click()
        for _ in range(15):
            page.get_by_role('button',name='刷新通知',exact=True).click()
            if page.locator('.order-row').filter(has_text=coupon_title).count():break
            page.wait_for_timeout(400)
        expect(page.locator('.order-row').filter(has_text=coupon_title)).to_be_visible()
        if page.get_by_role('button',name='标为已读',exact=True).count():page.get_by_role('button',name='标为已读',exact=True).first.click()
        page.screenshot(path='evidence/browser-notifications.png',full_page=True)
        page.get_by_role('button',name='发现好店').click();page.get_by_label('搜索商家').fill('不存在的演示商家')
        page.get_by_role('button',name='搜索好店 ↗').click();expect(page.locator('.empty')).to_be_visible()
        # Exercise a real authorization rejection through Vue's fetch helper.
        denied=page.evaluate("""async()=>{const r=await fetch('/api/admin/events',{headers:{Authorization:'Bearer '+sessionStorage.getItem('citylive-token')}});const data=await r.json();return data.detail+' ('+r.status+')'}""")
        assert '403' in denied
        page.get_by_label('搜索商家').fill('');page.get_by_role('button',name='搜索好店 ↗').click()
        expect(page.locator('.shop-card')).to_have_count(3)
        page.set_viewport_size({'width':390,'height':844});page.screenshot(path='evidence/browser-mobile.png',full_page=True)
        overflow=page.evaluate('document.documentElement.scrollWidth>window.innerWidth');assert not overflow
        browser.close()
    # 403 is an intentional permission check. Other browser/runtime errors fail the run.
    unexpected=[e for e in console_errors if '403' not in e]
    assert not page_errors and not unexpected,{'page_errors':page_errors,'console_errors':unexpected}
    evidence={'passed':True,'browser':'headless Microsoft Edge / Playwright','network':'real API, no mocks',
       'coupon_id':coupon_id,'coupon_title':coupon_title,
       'operations':['login','search shop 12','view coupons','fresh coupon claim via browser','expired state','own orders',
                     'async notifications','mark read','empty search','403 response','mobile overflow check'],
       'permission_error':denied,'page_errors':page_errors,'unexpected_console_errors':unexpected,'requests':requests}
    Path('evidence/browser-smoke.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    print('PASS: real browser business flow; evidence/browser-smoke.json and screenshots saved')


if __name__=='__main__':main()
