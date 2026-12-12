"""Repeat-safe demo inserts. Preserve existing stock, orders and passwords."""
from datetime import timedelta
from app.config import settings
from app.db import SessionLocal, now
from app.models import User, Shop, Coupon
from app.security import hash_password


def seed():
    if not settings().demo_seed_enabled:
        print('Demo seed disabled. Create the first administrator with python -m scripts.init_admin.')
        return
    if not settings().demo_password:
        raise RuntimeError('Set DEMO_PASSWORD in .env before seed')
    with SessionLocal() as db:
        # Flush shops before users: merchant ownership introduces a users -> shops FK.
        shops = [dict(id=12, name='拾光咖啡', branch='人民广场店', address='演示市中山路12号（自编地址）', district='中心区',
                      latitude='31.2304', longitude='121.4737', is_open=True, hours='09:00–21:00'),
                 dict(id=18, name='拾光咖啡', branch='滨江店', address='演示市滨江路18号（自编地址）', district='滨江区',
                      latitude='31.2380', longitude='121.4900', is_open=False, hours='10:00–20:00'),
                 dict(id=25, name='青禾轻食', branch='大学城店', address='演示市学府路25号（自编地址）', district='大学城区',
                      latitude='31.2500', longitude='121.4500', is_open=True, hours='10:30–20:30')]
        for item in shops:
            if not db.get(Shop, item['id']):
                db.add(Shop(**item))
        db.flush()
        for uid, name, role in [(1, 'alice', 'user'), (2, 'bob', 'user'), (3, 'admin', 'admin')]:
            if not db.get(User, uid):
                db.add(User(id=uid, username=name, role=role, password_hash=hash_password(settings().demo_password)))
        instant = now()
        data = [(101, 12, '咖啡第二杯半价券', 20, False), (102, 12, '限量一张 · 手冲立减券', 1, False),
                (103, 12, '已过期 · 秋日咖啡券', 5, True), (181, 18, '滨江店专享下午茶券', 8, False),
                (251, 25, '轻食双人餐优惠券', 15, False)]
        for cid, sid, title, stock, expired in data:
            if not db.get(Coupon, cid):
                db.add(Coupon(id=cid, shop_id=sid, title=title, stock=stock,
                    starts_at=instant-timedelta(days=30), ends_at=instant-timedelta(days=1) if expired else instant+timedelta(days=30)))
        db.commit()
    print('Demo seed ready (repeat-safe). Accounts: alice, bob, admin. Password: local .env DEMO_PASSWORD.')


if __name__ == '__main__':
    seed()
