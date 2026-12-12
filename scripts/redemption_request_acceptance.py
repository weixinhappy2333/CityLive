"""Real Vue + HTTP + MySQL copy-free redemption, with fresh isolated demo data.

Run from project root: python -m scripts.redemption_request_acceptance
Credentials go only to ignored runtime/private; evidence never contains tokens.
"""
import argparse
import asyncio
import json
import os
import secrets
from datetime import timedelta
from pathlib import Path
import httpx
from playwright.async_api import async_playwright, expect
from app.config import settings
from app.db import now
from scripts.merchant_acceptance import snapshot

BASE = os.environ.get('ACCEPTANCE_API_URL', 'http://127.0.0.1:18012')
WEB = os.environ.get('ACCEPTANCE_WEB_URL', 'http://127.0.0.1:15173')


async def main(grace=False):
    OUT = Path('evidence/redemption-grace' if grace else 'evidence/redemption-request')
    OUT.mkdir(parents=True, exist_ok=True)
    batch = secrets.token_hex(5)
    password = secrets.token_urlsafe(18)
    names = {key: key + '_' + batch for key in ['customer', 'other', 'clerk', 'foreign']}
    private = Path('runtime/private'); private.mkdir(parents=True, exist_ok=True)
    access_file = 'latest-redemption-grace-access.json' if grace else 'latest-redemption-access.json'
    (private / access_file).write_text(json.dumps({'accounts': names, 'password': password}), encoding='utf-8')
    report = {'batch': batch, 'services': 'real MySQL / Redis / FastAPI / Vue', 'browser': 'Microsoft Edge / Playwright', 'mocks': False}
    errors, traffic, secrets_used = [], [], [password]
    async with httpx.AsyncClient(base_url=BASE, trust_env=False, timeout=15) as http:
        async def login(name, pwd):
            response = await http.post('/auth/login', json={'username': name, 'password': pwd})
            assert response.status_code == 200, response.text
            token = response.json()['access_token']; secrets_used.append(token)
            return {'Authorization': 'Bearer ' + token}
        admin = await login(os.environ.get('ACCEPTANCE_ADMIN_USERNAME', 'admin'), os.environ.get('ACCEPTANCE_ADMIN_PASSWORD') or settings().demo_password)
        identities = {}
        for key, shop in [('clerk', 12), ('foreign', 18)]:
            response = await http.post('/admin/merchants', headers=admin, json={'username': names[key], 'password': password, 'shop_id': shop})
            assert response.status_code == 201, response.text
            identities[key] = response.json()
        response = await http.post('/auth/register', json={'username': names['other'], 'password': password})
        assert response.status_code == 201
        other = await login(names['other'], password)
        foreign = await login(names['foreign'], password)

        async with async_playwright() as p:
            edge = Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
            browser = await p.chromium.launch(executable_path=str(edge) if edge.exists() else None, headless=True)
            async def page_for(key, register=False):
                context = await browser.new_context(viewport={'width': 1440, 'height': 1000})
                page = await context.new_page()
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.on('response', lambda r: traffic.append({'side': key, 'path': r.url.split('/api')[-1],
                    'method': r.request.method, 'status': r.status, 'request_id': r.headers.get('x-request-id')}) if '/api/' in r.url else None)
                await page.goto(WEB)
                await page.get_by_role('button', name='登录', exact=True).click()
                if register: await page.get_by_role('button', name='去注册', exact=True).click()
                await page.get_by_label('账号', exact=True).fill(names[key])
                await page.get_by_label('密码', exact=True).fill(password)
                await page.get_by_role('button', name='注册并登录 ↗' if register else '登录 ↗', exact=True).click()
                await expect(page.get_by_role('button', name=names[key]+' · 退出', exact=True)).to_be_visible()
                token = await page.evaluate("sessionStorage.getItem('citylive-token')")
                secrets_used.append(token)
                return page, {'Authorization': 'Bearer ' + token}

            merchant, merchant_auth = await page_for('clerk')
            await merchant.get_by_role('button', name='商家后台', exact=False).click()
            await expect(merchant.get_by_test_id('pending-redemptions')).to_be_visible()
            await expect(merchant.locator('.workspace')).to_have_attribute('aria-busy', 'false')
            title = '自编免费券·免复制到店核销-'+batch
            if grace:
                opens_at = now() - timedelta(minutes=1)
                expires_at = now() + timedelta(seconds=45)
                response = await http.post('/merchant/coupons', headers=merchant_auth, json={
                    'title': title, 'quantity': 1,
                    'starts_at': opens_at.isoformat()+'Z', 'ends_at': expires_at.isoformat()+'Z',
                    'use_starts_at': opens_at.isoformat()+'Z', 'use_ends_at': expires_at.isoformat()+'Z',
                })
                assert response.status_code == 201, response.text
                cid = response.json()['id']
                await merchant.get_by_role('button', name='刷新本店券', exact=True).click()
            else:
                await merchant.get_by_label('券名称', exact=True).fill(title)
                await merchant.get_by_label('发放总量', exact=True).fill('1')
                async with merchant.expect_response(lambda r: r.url.endswith('/merchant/coupons') and r.request.method == 'POST') as waiting:
                    await merchant.get_by_role('button', name='保存券草稿', exact=True).click()
                response = await waiting.value
                assert response.status == 201
                cid = (await response.json())['id']
            card = merchant.get_by_test_id(f'merchant-coupon-{cid}')
            async with merchant.expect_response(lambda r: r.url.endswith(f'/merchant/coupons/{cid}/publish')) as waiting:
                await card.get_by_role('button', name='发布', exact=True).click()
            assert (await waiting.value).status == 200
            before = snapshot(cid)

            customer, customer_auth = await page_for('customer', register=True)
            await customer.get_by_label('搜索商家').fill('12')
            await customer.get_by_role('button', name='搜索好店 ↗').click()
            await customer.get_by_test_id('shop-12').click()
            async with customer.expect_response(lambda r: r.url.endswith(f'/coupons/{cid}/claim')) as waiting:
                await customer.get_by_test_id(f'coupon-{cid}').get_by_role('button', name='立即领取', exact=True).click()
            response = await waiting.value
            assert response.status == 201
            claim = await response.json(); oid = claim['order']['id']
            report.update(coupon_id=cid, order_id=oid, merchant=identities['clerk'], before_claim=before, after_claim=snapshot(cid))
            await customer.get_by_role('button', name='我的券包', exact=False).click()
            order = customer.get_by_test_id(f'order-{oid}')
            async with customer.expect_response(lambda r: r.url.endswith(f'/orders/{oid}/redemption-request')) as waiting:
                await order.get_by_role('button', name='申请核销', exact=True).click()
            response = await waiting.value
            assert response.status == 200
            requested = await response.json()
            wait_status = order.get_by_role('status')
            await expect(wait_status).to_contain_text('等待商家确认，最晚')
            await expect(wait_status.locator('time')).to_have_attribute('datetime', requested['redemption_confirm_by'])
            await customer.screenshot(path=str(OUT/'customer-waiting.png'), full_page=True)
            # No merchant navigation or manual refresh after request: wait for its timer.
            pending = merchant.get_by_test_id(f'pending-order-{oid}')
            await expect(pending).to_be_visible(timeout=12000)
            await expect(pending.get_by_text('新申请', exact=True)).to_be_visible()
            await expect(pending).to_have_class('order-row new-redemption')
            await expect(merchant.get_by_test_id('pending-redemptions').get_by_role('status')).to_contain_text('新核销申请')
            await expect(pending.locator('time')).to_have_attribute('datetime', requested['redemption_confirm_by'])
            assert await wait_status.locator('time').inner_text() == await pending.locator('time').inner_text()
            await merchant.screenshot(path=str(OUT/'merchant-pending.png'), full_page=True)
            report['pending_database'] = snapshot(cid)
            report['merchant_automatic_poll'] = True

            checks = {}
            async def check(label, method, path, headers, expected):
                r = await http.request(method, path, headers=headers)
                checks[label] = {'status': r.status_code, 'body': r.json(), 'request_id': r.headers.get('x-request-id')}
                assert r.status_code == expected, (label, r.text)
                return r.json()
            replay = await check('duplicate_request', 'POST', f'/orders/{oid}/redemption-request', customer_auth, 200)
            assert replay['redemption_requested_at'] == requested['redemption_requested_at']
            assert replay['redemption_confirm_by'] == requested['redemption_confirm_by']
            await check('other_account_request', 'POST', f'/orders/{oid}/redemption-request', other, 404)
            await check('ordinary_user_confirm', 'POST', f'/merchant/redemption-requests/{oid}/confirm', customer_auth, 403)
            await check('other_shop_confirm', 'POST', f'/merchant/redemption-requests/{oid}/confirm', foreign, 403)
            foreign_list = await check('other_shop_pending', 'GET', '/merchant/redemption-requests?size=50', foreign, 200)
            assert oid not in [o['id'] for o in foreign_list['items']]
            own_list = await check('own_shop_pending', 'GET', '/merchant/redemption-requests?size=50', merchant_auth, 200)
            assert len([o for o in own_list['items'] if o['id'] == oid]) == 1

            if grace:
                assert requested['valid_until'] == expires_at.isoformat()+'Z'
                confirm_after = expires_at + timedelta(minutes=1)
                print(f'Order #{oid}: waiting for server time {confirm_after.isoformat()}Z to confirm in the browser.', flush=True)
                await asyncio.sleep(max(0, (confirm_after - now()).total_seconds()))
                own = await check('customer_still_waits_after_expiry', 'GET', f'/orders/{oid}', customer_auth, 200)
                assert own['status'] == 'expired' and own['redemption_pending']
                await expect(wait_status).to_contain_text('等待商家确认，最晚')
                await expect(order.get_by_role('button', name='查看核销凭证')).to_have_count(0, timeout=12000)
                await expect(pending.get_by_text('新申请', exact=True)).to_be_visible()
                await customer.screenshot(path=str(OUT/'customer-after-expiry.png'), full_page=True)
                await merchant.get_by_test_id('pending-redemptions').screenshot(path=str(OUT/'merchant-after-expiry.png'))

            async with merchant.expect_response(lambda r: r.url.endswith(f'/merchant/redemption-requests/{oid}/confirm')) as waiting:
                await pending.get_by_role('button', name='确认核销', exact=True).click()
            response = await waiting.value
            assert response.status == 200
            redeemed = await response.json()
            assert redeemed['redeemed_by'] == identities['clerk']['id'] and redeemed['redeemed_at']
            if grace:
                assert confirm_after.isoformat()+'Z' <= redeemed['redeemed_at'] < requested['redemption_confirm_by']
                report['grace_confirmation'] = {'original_expiry': requested['valid_until'],
                    'confirmed_at': redeemed['redeemed_at'], 'deadline': requested['redemption_confirm_by']}
            await expect(pending).to_have_count(0)
            await expect(merchant.locator('.workspace')).to_have_attribute('aria-busy', 'false')
            await merchant.screenshot(path=str(OUT/'merchant-confirmed.png'), full_page=True)
            # No customer reload/click: its periodic read must observe redemption.
            await expect(order.get_by_text('已核销', exact=True)).to_be_visible(timeout=12000)
            await expect(order).to_contain_text('核销时间')
            await expect(customer.locator('.alert.success')).to_contain_text(f'订单 #{oid} 已核销，商家已确认。')
            await customer.screenshot(path=str(OUT/'customer-redeemed.png'), full_page=True)
            report['customer_automatic_poll'] = True
            report['after_confirm'] = snapshot(cid)
            await check('duplicate_confirm', 'POST', f'/merchant/redemption-requests/{oid}/confirm', merchant_auth, 409)
            await check('request_after_redemption', 'POST', f'/orders/{oid}/redemption-request', customer_auth, 409)
            own = await check('customer_observes_redeemed', 'GET', f'/orders/{oid}', customer_auth, 200)
            assert own == redeemed
            final = snapshot(cid)
            assert final['stock'] == 0 and len(final['orders']) == 1
            assert final['orders'] == report['after_confirm']['orders']
            # Notifications may arrive later; wait for actual worker delivery.
            for _ in range(30):
                if snapshot(cid)['notification_count'] == 1: break
                await asyncio.sleep(.3)
            assert snapshot(cid)['notification_count'] == 1
            report['final_database'] = snapshot(cid)
            report['http_checks'] = checks
            report['requests'] = traffic
            report['page_errors'] = errors
            assert not errors, errors
            await browser.close()
    log = Path('runtime/events.jsonl').read_text(encoding='utf-8')
    assert all(s not in log for s in secrets_used)
    report['sensitive_log_audit'] = 'No test passwords or session tokens in application logs'
    report['passed'] = True
    report['checked_at_utc'] = now().isoformat()+'Z'
    (OUT/'browser-http-mysql.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'PASS: order #{oid}, coupon #{cid}: browser claim/request/confirm + automatic refresh; owner/shop isolation and duplicates checked.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--grace', action='store_true', help='Confirm a short-lived test order at least one minute after expiry')
    asyncio.run(main(parser.parse_args().grace))
