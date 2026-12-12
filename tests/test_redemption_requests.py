"""Real MySQL: owner requests, shop-scoped queue and shared locked redemption."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import pytest
from fastapi import HTTPException
from sqlalchemy import text
from app.db import SessionLocal, now
from app.models import User, Order, Coupon
from app.commerce import request_redemption, confirm_redemption_request, redeem_order
from app.security import voucher_code
from app.services import claim_coupon
from tests.test_merchant import admin, merchant, login, unique, PASSWORD, new_coupon
from app.config import settings


def claimed(db):
    coupon = new_coupon(db)
    order, _ = claim_coupon(db, 1, coupon.id, 12)
    return order['id'], coupon.id


def test_owner_request_idempotence_shop_scope_and_confirm(client, db, alice, admin, merchant):
    headers, identity = merchant
    oid, cid = claimed(db)
    path = f'/orders/{oid}/redemption-request'
    assert client.post(path).status_code == 401
    bob = login(client, 'bob', settings().demo_password)
    assert client.post(path, headers=bob).status_code == 404
    assert client.post(f'/merchant/redemption-requests/{oid}/confirm', headers=headers).status_code == 409
    first = client.post(path, headers=alice)
    second = client.post(path, headers=alice)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()['redemption_pending'] and first.json()['redeemed_at'] is None
    assert client.post(f'/merchant/redemption-requests/{oid}/confirm', headers=alice).status_code == 403
    assert client.get('/merchant/redemption-requests', headers=alice).status_code == 403
    name = unique('foreign')
    assert client.post('/admin/merchants', headers=admin, json={'username': name, 'password': PASSWORD, 'shop_id': 18}).status_code == 201
    foreign = login(client, name)
    assert oid not in [o['id'] for o in client.get('/merchant/redemption-requests', headers=foreign).json()['items']]
    assert client.post(f'/merchant/redemption-requests/{oid}/confirm', headers=foreign).status_code == 403
    pending = client.get('/merchant/redemption-requests?size=50', headers=headers).json()
    assert len([o for o in pending['items'] if o['id'] == oid]) == 1
    assert client.get('/merchant/redemption-requests?page=0', headers=headers).status_code == 422
    # Withdrawal only stops new claims; the order remains usable.
    db.rollback(); db.get(Coupon, cid).publication_status = 'withdrawn'; db.commit()
    result = client.post(f'/merchant/redemption-requests/{oid}/confirm', headers=headers)
    assert result.status_code == 200
    redeemed = result.json()
    assert redeemed['status'] == 'redeemed' and not redeemed['redemption_pending']
    assert redeemed['redeemed_at'] and redeemed['redeemed_by'] == identity['id']
    assert client.post(f'/merchant/redemption-requests/{oid}/confirm', headers=headers).status_code == 409
    assert client.post(path, headers=alice).status_code == 409
    assert client.get(f'/orders/{oid}', headers=alice).json() == redeemed
    assert oid not in [o['id'] for o in client.get('/merchant/redemption-requests?size=50', headers=headers).json()['items']]
    db.rollback(); assert db.get(Coupon, cid).stock == 1


@pytest.mark.parametrize('condition', ['expired', 'future', 'mismatch'])
def test_invalid_request_does_not_record_pending(client, db, alice, condition):
    oid, _ = claimed(db)
    order = db.get(Order, oid)
    if condition == 'expired': order.valid_until = now() - timedelta(seconds=1)
    elif condition == 'future': order.valid_from = now() + timedelta(days=1)
    else: order.shop_id = 18
    db.commit()
    assert client.post(f'/orders/{oid}/redemption-request', headers=alice).status_code == 409
    db.refresh(order)
    assert order.redemption_requested_at is None and order.redeemed_at is None


@pytest.fixture
def redemption_clock(monkeypatch):
    instant = datetime(2026, 12, 12, 13, 59)  # 21:59 in the UI's Asia/Shanghai timezone.

    def set_time(value):
        nonlocal instant
        instant = value

    monkeypatch.setattr('app.commerce.now', lambda: instant)
    monkeypatch.setattr('app.services.now', lambda: instant)
    return set_time


def set_use_window(db, oid):
    end = datetime(2026, 12, 12, 14)
    order = db.get(Order, oid)
    order.valid_from = end - timedelta(hours=1)
    order.valid_until = end
    db.commit()
    return end


def test_request_at_2159_confirm_at_2201_only_at_own_shop(client, db, alice, merchant, admin, redemption_clock):
    headers, identity = merchant
    oid, _ = claimed(db)
    end = set_use_window(db, oid)
    path = f'/orders/{oid}/redemption-request'
    confirm = f'/merchant/redemption-requests/{oid}/confirm'
    first = client.post(path, headers=alice)
    assert first.status_code == 200
    assert first.json()['redemption_requested_at'] == '2026-12-12T13:59:00Z'
    assert first.json()['redemption_confirm_by'] == '2026-12-12T14:05:00Z'
    redemption_clock(end - timedelta(seconds=1))
    replay = client.post(path, headers=alice)
    assert replay.status_code == 200 and replay.json() == first.json()

    redemption_clock(end + timedelta(minutes=1))
    assert client.post(path, headers=alice).status_code == 409
    own = client.get(f'/orders/{oid}', headers=alice).json()
    assert own['status'] == 'expired' and own['redemption_pending'] and not own['redemption_timed_out']
    assert own['redemption_confirm_by'] == first.json()['redemption_confirm_by']
    listing = client.get('/merchant/redemption-requests?size=50', headers=headers).json()
    assert [row for row in listing['items'] if row['id'] == oid] == [own]

    foreign_name = unique('grace_other')
    assert client.post('/admin/merchants', headers=admin, json={
        'username': foreign_name, 'password': PASSWORD, 'shop_id': 18,
    }).status_code == 201
    foreign = login(client, foreign_name)
    foreign_items = client.get('/merchant/redemption-requests', headers=foreign).json()['items']
    assert oid not in [order['id'] for order in foreign_items]
    assert client.post(confirm, headers=foreign).status_code == 403
    voucher = client.get(f'/orders/{oid}/voucher', headers=alice).json()['code']
    assert client.post('/merchant/redeem', json={'code': voucher}, headers=headers).status_code == 409
    confirmed = client.post(confirm, headers=headers)
    assert confirmed.status_code == 200
    assert confirmed.json()['redeemed_at'] == '2026-12-12T14:01:00Z'
    assert confirmed.json()['redeemed_by'] == identity['id']
    assert client.post(confirm, headers=headers).status_code == 409


@pytest.mark.parametrize(('offset', 'expected'), [(-1, 200), (0, 409)])
def test_confirmation_cutoff_to_the_second(client, db, alice, merchant, redemption_clock, offset, expected):
    headers, _ = merchant
    oid, _ = claimed(db)
    end = set_use_window(db, oid)
    assert client.post(f'/orders/{oid}/redemption-request', headers=alice).status_code == 200
    redemption_clock(end + timedelta(minutes=5, seconds=offset))
    own = client.get(f'/orders/{oid}', headers=alice).json()
    assert own['redemption_pending'] is (offset < 0)
    assert own['redemption_timed_out'] is (offset >= 0)
    listing = client.get('/merchant/redemption-requests?size=50', headers=headers).json()
    assert (oid in [row['id'] for row in listing['items']]) is (offset < 0)
    result = client.post(f'/merchant/redemption-requests/{oid}/confirm', headers=headers)
    assert result.status_code == expected
    if expected == 409:
        assert '确认超时' in result.json()['detail']
        order = db.get(Order, oid)
        db.refresh(order)
        assert order.status == 'claimed' and order.redeemed_at is None


@pytest.mark.parametrize('seconds_after_expiry', [0, 60])
def test_new_request_is_rejected_at_and_after_expiry(client, db, alice, redemption_clock, seconds_after_expiry):
    oid, _ = claimed(db)
    end = set_use_window(db, oid)
    redemption_clock(end + timedelta(seconds=seconds_after_expiry))
    assert client.post(f'/orders/{oid}/redemption-request', headers=alice).status_code == 409
    own = client.get(f'/orders/{oid}', headers=alice).json()
    assert own['redemption_requested_at'] is None
    assert own['redemption_confirm_by'] is None
    assert not own['redemption_pending'] and not own['redemption_timed_out']


def race_calls(actions):
    gate = threading.Barrier(2)
    def run(action):
        with SessionLocal() as db:
            connection = db.scalar(text('SELECT CONNECTION_ID()'))
            gate.wait(timeout=10)
            try: return {'status': 200, 'connection': connection, 'data': action(db)}
            except HTTPException as exc: return {'status': exc.status_code, 'connection': connection}
    with ThreadPoolExecutor(2) as pool: result = list(pool.map(run, actions))
    assert len({r['connection'] for r in result}) == 2
    return result


def test_concurrent_requests_then_confirm_once(db, merchant):
    _, identity = merchant
    oid, _ = claimed(db)
    def apply(session): return request_redemption(oid, session.get(User, 1), session)
    requests = race_calls([apply, apply])
    assert [r['status'] for r in requests] == [200, 200]
    assert requests[0]['data'] == requests[1]['data']
    def confirm(session): return confirm_redemption_request(session, session.get(User, identity['id']), oid)
    results = race_calls([confirm, confirm])
    assert sorted(r['status'] for r in results) == [200, 409]
    db.rollback(); order = db.get(Order, oid)
    assert order.status == 'redeemed' and order.redeemed_by == identity['id']


def test_manual_voucher_and_request_confirmation_share_lock(db, merchant):
    _, identity = merchant
    oid, _ = claimed(db)
    request_redemption(oid, db.get(User, 1), db)
    code = voucher_code(db.get(Order, oid)); db.rollback()
    def confirm(session): return confirm_redemption_request(session, session.get(User, identity['id']), oid)
    def manual(session): return redeem_order(session, session.get(User, identity['id']), code)
    result = race_calls([confirm, manual])
    assert sorted(r['status'] for r in result) == [200, 409]


def test_existing_unrequested_order_still_supports_manual_redemption(db, merchant):
    _, identity = merchant
    oid, _ = claimed(db)
    order = db.get(Order, oid)
    assert order.redemption_requested_at is None
    redeemed = redeem_order(db, db.get(User, identity['id']), voucher_code(order))
    assert redeemed['status'] == 'redeemed' and redeemed['redemption_requested_at'] is None
