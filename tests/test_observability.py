import json
from sqlalchemy import event
from app.db import engine
from app.config import settings
from app.services import redis_client


def test_cache_read_paths_count_real_mysql_queries(client,monkeypatch):
    queries=[]
    def before_cursor(conn,cursor,statement,parameters,context,executemany):
        if statement.lstrip().upper().startswith('SELECT') and 'FROM shops' in statement:
            queries.append(statement)
    event.listen(engine,'before_cursor_execute',before_cursor)
    try:
        redis_client().delete(settings().cache_prefix+':12')
        first=client.get('/shop/12');count1=len(queries)
        second=client.get('/shop/12');count2=len(queries)
        monkeypatch.setattr(settings(),'redis_url','redis://127.0.0.1:19998/0')
        fallback=client.get('/shop/12');count3=len(queries)
        assert count1==1 and count2==1 and count3==2
        assert [r.headers['X-Cache'] for r in [first,second,fallback]]==['miss','hit','unavailable']
        from pathlib import Path
        Path('evidence/cache-paths.json').write_text(json.dumps({'actual_mysql_shop_selects_cumulative':[count1,count2,count3],
           'responses':[{'status':r.status_code,'cache':r.headers['X-Cache']} for r in [first,second,fallback]],
           'failure_method':'Configured unavailable TCP port, no mock Redis','ttl_test':'test_cache_ttl_expires_in_real_redis'},indent=2),encoding='utf-8')
    finally:
        event.remove(engine,'before_cursor_execute',before_cursor)


def test_identity_cannot_be_chosen_in_claim_body(client,alice):
    result=client.post('/coupons/101/claim',headers=alice,json={'shop_id':12,'user_id':2})
    assert result.status_code==422
    assert client.get('/orders/me',headers={'Authorization':'Bearer garbage'}).status_code==401
