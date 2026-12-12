"""Build a secret-free reproducible inspection bundle from current real state."""
import json
import platform
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from sqlalchemy import text, select, func
from app.db import engine, SessionLocal, now
from app.services import redis_client
from app.models import Order, NotificationEvent, Notification, Coupon


def main():
    root=Path.cwd();evidence=root/'evidence'
    http=json.loads((evidence/'http-acceptance.json').read_text(encoding='utf-8'))
    browser=json.loads((evidence/'browser-smoke.json').read_text(encoding='utf-8'))
    merchant=json.loads((evidence/'merchant-lifecycle.json').read_text(encoding='utf-8'))
    clean=json.loads((evidence/'clean-room/summary.json').read_text(encoding='utf-8'))
    cache_limits=json.loads((evidence/'cache-limit/acceptance.json').read_text(encoding='utf-8'))
    redis_process=json.loads((evidence/'cache-limit/redis-process-recovery.json').read_text(encoding='utf-8'))
    redemption=json.loads((evidence/'redemption-request/browser-http-mysql.json').read_text(encoding='utf-8'))
    checks=http['checks']
    event_id=checks['notification']['event_id']
    order_id=checks['notification']['notification']['order_id']
    trace=next(r['request_id'] for r in checks['http_concurrency']['responses'] if r['status']==201)
    lines=[]
    for line in (root/'runtime/events.jsonl').read_text(encoding='utf-8').splitlines():
        try:record=json.loads(line)
        except json.JSONDecodeError:continue
        if record.get('request_id')==trace or record.get('event_id')==event_id:
            lines.append(record)
    (evidence/'request-notification-trace.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in lines),encoding='utf-8')
    required={'coupon_claim','http_request','notification_published','notification_completed','notification_duplicate'}
    found={r['event'] for r in lines}
    assert required <= found, f'Missing correlated log events: {required-found}'
    tree=ET.parse(evidence/'redemption-request/pytest.xml').getroot().find('testsuite')
    with SessionLocal() as db:
        order=db.get(Order,order_id);event_row=db.get(NotificationEvent,event_id)
        notification=db.scalar(select(Notification).where(Notification.event_id==event_id))
        assert order and notification and event_row.state=='completed'
        tables=[dict(row) for row in db.execute(text("SELECT TABLE_NAME, ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME")).mappings()]
        indexes={name:[dict(row) for row in db.execute(text(f'SHOW INDEX FROM {name}')).mappings()] for name in ['users','shops','coupons','orders','notification_events','notifications','auth_sessions','auth_throttles','cache_delete_tasks']}
        (evidence/'schema-indexes.json').write_text(json.dumps({'tables':tables,'indexes':indexes},ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        versions={'python':platform.python_version(),'mysql':db.scalar(text('SELECT VERSION()')),'redis':redis_client().info('server')['redis_version']}
    versions['node']=subprocess.check_output(['node','--version'],text=True).strip()
    report={'checked_at_utc':now().isoformat()+'Z','version':'0.5.0','scope':'copy-free customer request, shop-scoped merchant confirmation, locked redemption and full backend regression',
      'versions':versions,'pytest':dict(tree.attrib),'http_passed':http['passed'],'browser_passed':browser['passed'],
      'pytest_source':'evidence/redemption-request/pytest.xml',
      'copy_free_redemption_passed':redemption['passed'],'copy_free_order_id':redemption['order_id'],
      'copy_free_evidence':'evidence/redemption-request/browser-http-mysql.json',
      'evidence_dates':{'http':http.get('checked_at_utc'),'browser':browser.get('checked_at_utc'),
                        'merchant_lifecycle':merchant.get('checked_at_utc'),'copy_free_redemption':redemption.get('checked_at_utc')},
      'historical_cache_fault_evidence':{'version':'0.4.0','path':'evidence/cache-limit/','full_fault_scripts_retested_this_increment':False},
      'merchant_lifecycle_passed':merchant['passed'],'cache_and_limits_passed':cache_limits['result']=='passed',
      'real_redis_process_recovery_passed':redis_process['result']=='passed',
      'historical_native_clean_room':{'version':'0.3.0','passed':clean['passed'],'current_version_retested':False},
      'migration_preservation':json.loads((evidence/'redemption-request/migration-after.json').read_text(encoding='utf-8')),
      'trace_request_id':trace,'trace_events':sorted(found),
      'docker':{'verified':False,'reason':'Docker CLI/daemon and WSL distribution are not installed on this host; Compose was parsed and checked statically only'},
      'https':{'verified':False,'reason':'No authorized remote deployment host, domain or TLS configuration supplied'},
      'demo_stock_102_preserved':None}
    with SessionLocal() as db:report['demo_stock_102_preserved']=db.get(Coupon,102).stock
    (evidence/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Evidence summary, actual schema/indexes, and correlated request -> order -> notification logs exported.')


if __name__=='__main__':main()
