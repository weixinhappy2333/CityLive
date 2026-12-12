"""Native clean-room acceptance: fresh sources/venv/npm/MySQL/Redis, no main data resets.

Requires installed Python 3.12, Node and MySQL binaries; this is not Docker verification.
All spawned processes and credentials belong to a new work directory and are cleaned up.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
import venv
import httpx
import pymysql
from redis import Redis


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        return sock.getsockname()[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-bin',default=r'C:\Program Files\MySQL\MySQL Server 8.0\bin')
    parser.add_argument('--redis-server')
    args=parser.parse_args()
    source=Path(__file__).resolve().parents[1]
    work=source.parents[1]/'work'/('citylive-clean-'+secrets.token_hex(5))
    project=work/'source';project.mkdir(parents=True)
    evidence=source/'evidence/clean-room';evidence.mkdir(parents=True,exist_ok=True)
    mysql_bin=Path(args.mysql_bin)
    if args.redis_server:
        redis_exe=Path(args.redis_server)
    else:
        paths=json.loads((source/'runtime/paths.json').read_text(encoding='utf-8-sig'))
        redis_exe=Path(paths['runtime_root'])/'redis/redis-server.exe'
    if not redis_exe.is_file() or not (mysql_bin/'mysqld.exe').is_file():
        raise RuntimeError('Provide native MySQL and Redis binaries; see --help')
    for name in ['app','scripts','migrations','docker','frontend']:
        shutil.copytree(source/name,project/name,ignore=shutil.ignore_patterns('node_modules','dist','__pycache__','*.pyc'))
    for name in ['alembic.ini','.env.example','requirements.lock.txt','requirements-dev.lock.txt','compose.yaml','Dockerfile','.dockerignore']:
        shutil.copy2(source/name,project/name)
    runtime=project/'runtime';runtime.mkdir()
    processes=[];handles=[];report={'kind':'native clean room, not Docker','source_path':str(source),'work_path':str(work),'steps':[]}
    def step(message):
        print(message,flush=True);report['steps'].append(message)
    def run(command,label,env=None,check=True,cwd=project):
        with (work/(label+'.log')).open('ab') as output:
            result=subprocess.run([str(x) for x in command],cwd=cwd,env=env,stdout=output,stderr=subprocess.STDOUT,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        if check and result.returncode:
            raise RuntimeError(label+' failed; inspect its private work log')
        return result.returncode
    def spawn(command,label,env=None):
        output=(work/(label+'.log')).open('ab');handles.append(output)
        process=subprocess.Popen([str(x) for x in command],cwd=project,env=env,stdout=output,stderr=subprocess.STDOUT,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        processes.append(process)
        return process
    def stop(process):
        if process.poll() is not None:return
        if os.name=='nt':
            subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        else:process.terminate()
        process.wait(timeout=15)
    def wait_for(check,label,attempts=150):
        for _ in range(attempts):
            try:
                result=check()
                if result:return result
            except Exception:pass
            time.sleep(.2)
        raise RuntimeError(label+' did not become ready')
    mysql_port,redis_port,api_port,web_port=[free_port() for _ in range(4)]
    app_password=secrets.token_urlsafe(24);root_password=secrets.token_urlsafe(24)
    admin_password=secrets.token_urlsafe(18);secret=secrets.token_urlsafe(48)
    clean_env=os.environ.copy()
    clean_env.update(DATABASE_URL=f'mysql+pymysql://citylive:{app_password}@127.0.0.1:{mysql_port}/citylive_clean?charset=utf8mb4',
       REDIS_URL=f'redis://127.0.0.1:{redis_port}/0',SESSION_SECRET=secret,ENVIRONMENT='production',DEMO_SEED_ENABLED='false',
       DEMO_PASSWORD='',API_PROXY_TARGET=f'http://127.0.0.1:{api_port}',PYTHONIOENCODING='utf-8',
       CACHE_PREFIX='citylive:clean:shop',STREAM_NAME='citylive:clean:notifications',STREAM_GROUP='clean-workers')
    (project/'.env').write_text(''.join(f'{key}={clean_env[key]}\n' for key in ['DATABASE_URL','REDIS_URL','SESSION_SECRET','ENVIRONMENT','DEMO_SEED_ENABLED','DEMO_PASSWORD','CACHE_PREFIX','STREAM_NAME','STREAM_GROUP']),encoding='utf-8')
    def connect(root=False):
        return pymysql.connect(host='127.0.0.1',port=mysql_port,user='root' if root else 'citylive',
                               password=root_password if root else app_password,
                               database=None if root else 'citylive_clean',autocommit=True,
                               cursorclass=pymysql.cursors.DictCursor,connect_timeout=2)
    def query(sql,params=None):
        with connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql,params)
                return cursor.fetchall()
    def durable_snapshot():
        return {name:query(sql) for name,sql in {
          'coupons':'SELECT id,stock,total_quantity,publication_status FROM coupons ORDER BY id',
          'orders':'SELECT id,status,redeemed_at,redeemed_by,valid_until FROM orders ORDER BY id',
          'notifications':'SELECT id,event_id,order_id,user_id FROM notifications ORDER BY id'}.items()}
    try:
        step('Creating a fresh Python virtual environment and installing the locked dependencies.')
        venv.EnvBuilder(with_pip=True).create(project/'.venv')
        python=project/'.venv/Scripts/python.exe'
        run([python,'-m','pip','install','--disable-pip-version-check','-r','requirements-dev.lock.txt'],'pip-install')
        run([python,'-m','pip','check'],'pip-check')
        node=Path(shutil.which('node'));npm_cli=node.parent/'node_modules/npm/bin/npm-cli.js'
        step('Running npm ci and a production Vue build in the copied source directory.')
        run([node,npm_cli,'ci'],'npm-ci',cwd=project/'frontend')
        run([node,npm_cli,'run','build'],'frontend-build',cwd=project/'frontend')
        data=runtime/'mysql-data';data.mkdir()
        step('Initializing a separate empty MySQL instance; the existing server is untouched.')
        run([mysql_bin/'mysqld.exe','--no-defaults','--initialize-insecure',f'--datadir={data}','--console'],'mysql-initialize')
        mysql_command=[mysql_bin/'mysqld.exe','--no-defaults',f'--datadir={data}',f'--port={mysql_port}','--bind-address=127.0.0.1','--mysqlx=OFF']
        mysql_process=spawn(mysql_command,'mysql')
        def initialize_mysql():
            with pymysql.connect(host='127.0.0.1',port=mysql_port,user='root',password='',connect_timeout=1) as connection:
                with connection.cursor() as cursor:
                    cursor.execute('CREATE DATABASE citylive_clean CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci')
                    cursor.execute("CREATE USER 'citylive'@'%%' IDENTIFIED BY %s",(app_password,))
                    cursor.execute("GRANT ALL ON citylive_clean.* TO 'citylive'@'%'")
                    cursor.execute("ALTER USER 'root'@'localhost' IDENTIFIED BY %s",(root_password,))
                connection.commit()
            return True
        wait_for(initialize_mysql,'new MySQL')
        redis_dir=runtime/'redis';redis_dir.mkdir()
        redis_command=[redis_exe,'--bind','127.0.0.1','--port',str(redis_port),'--appendonly','yes','--dir',str(redis_dir)]
        redis_process=spawn(redis_command,'redis')
        redis=Redis(host='127.0.0.1',port=redis_port,decode_responses=True,socket_connect_timeout=.2,socket_timeout=.3)
        wait_for(redis.ping,'new Redis')
        step('Applying all Alembic migrations with demo seed disabled; checking zero users and shops.')
        run([python,'-m','scripts.initialize'],'initialize',env=clean_env)
        assert query('SELECT COUNT(*) n FROM users')[0]['n']==0
        assert query('SELECT COUNT(*) n FROM shops')[0]['n']==0
        report['empty_database_no_demo_users']=True
        bootstrap_env=clean_env|{'BOOTSTRAP_ADMIN_PASSWORD':admin_password}
        run([python,'-m','scripts.init_admin','--username','firstadmin'],'init-admin',env=bootstrap_env)
        assert query("SELECT COUNT(*) n FROM users WHERE role='admin'")[0]['n']==1
        assert run([python,'-m','scripts.init_admin','--username','secondadmin'],'init-admin-again',env=bootstrap_env,check=False)!=0
        report['first_admin_created_and_second_bootstrap_refused']=True
        api_command=[python,'-m','uvicorn','app.api:app','--host','127.0.0.1','--port',str(api_port)]
        worker_command=[python,'-m','app.worker']
        api_process=spawn(api_command,'api',clean_env);worker_process=spawn(worker_command,'worker',clean_env)
        base=f'http://127.0.0.1:{api_port}'
        with httpx.Client(base_url=base,trust_env=False,timeout=10) as client:
            wait_for(lambda:client.get('/health/ready').status_code==200,'clean API')
            login=client.post('/auth/login',json={'username':'firstadmin','password':admin_password});assert login.status_code==200
            admin_auth={'Authorization':'Bearer '+login.json()['access_token']}
            shop_ids=[]
            for branch in ['新店','另一分店']:
                result=client.post('/admin/shops',headers=admin_auth,json={'name':'干净环境验收店','branch':branch,'address':'自编测试地址','district':'验收区'})
                assert result.status_code==201
                shop_ids.append(result.json()['id'])
            spawn([node,project/'frontend/node_modules/vite/bin/vite.js','frontend','--host','127.0.0.1','--port',str(web_port),'--strictPort'],'frontend',clean_env)
            web=f'http://127.0.0.1:{web_port}'
            wait_for(lambda:httpx.get(web,trust_env=False).status_code==200,'clean frontend')
            acceptance_env=clean_env|{'ACCEPTANCE_API_URL':base,'ACCEPTANCE_WEB_URL':web,'ACCEPTANCE_SHOP_ID':str(shop_ids[0]),
              'ACCEPTANCE_FOREIGN_SHOP_ID':str(shop_ids[1]),'ACCEPTANCE_ADMIN_USERNAME':'firstadmin',
              'ACCEPTANCE_ADMIN_PASSWORD':admin_password,'ACCEPTANCE_EVIDENCE_DIR':str(evidence)}
            step('Running the full browser onboarding, registration, claim and redemption flow in the clean environment.')
            run([python,'-m','scripts.merchant_acceptance'],'merchant-acceptance',env=acceptance_env)
            report['browser_lifecycle']=json.loads((evidence/'merchant-lifecycle.json').read_text(encoding='utf-8'))['passed']
            step('Stopping the owned Redis; checking committed orders, cache fallback and queued notifications.')
            access=json.loads((runtime/'private/latest-acceptance-access.json').read_text())
            merchant_login=client.post('/auth/login',json={'username':access['accounts']['merchant'],'password':access['password']})
            user_login=client.post('/auth/login',json={'username':access['accounts']['first'],'password':access['password']})
            merchant_auth={'Authorization':'Bearer '+merchant_login.json()['access_token']}
            user_auth={'Authorization':'Bearer '+user_login.json()['access_token']}
            from scripts.merchant_acceptance import coupon_body
            result=client.post('/merchant/coupons',headers=merchant_auth,json=coupon_body('干净环境 Redis 恢复券'));assert result.status_code==201
            coupon_id=result.json()['id'];assert client.post(f'/merchant/coupons/{coupon_id}/publish',headers=merchant_auth).status_code==200
            stop(redis_process)
            result=client.post(f'/coupons/{coupon_id}/claim',headers=user_auth,json={'shop_id':shop_ids[0]});assert result.status_code==201
            order_id=result.json()['order']['id']
            assert client.get(f'/orders/{order_id}',headers=user_auth).status_code==200
            fallback=client.get(f'/shop/{shop_ids[0]}');assert fallback.headers['X-Cache']=='unavailable'
            health=client.get('/health/ready');assert health.status_code==503 and health.json()['business_available']
            def pending_event():
                row=query('SELECT id,state,publish_attempts,last_error FROM notification_events WHERE order_id=%s',(order_id,))[0]
                return row if row['state']=='queued' and row['publish_attempts']>0 else None
            pending=wait_for(pending_event,'persisted retry')
            before={'stock':query('SELECT stock FROM coupons WHERE id=%s',(coupon_id,))[0]['stock'],
                    'order':query('SELECT id,status FROM orders WHERE id=%s',(order_id,))[0],'event':pending,
                    'notification_count':query('SELECT COUNT(*) n FROM notifications WHERE order_id=%s',(order_id,))[0]['n']}
            assert before['stock']==0 and before['notification_count']==0
            redis_process=spawn(redis_command,'redis-recovered');wait_for(redis.ping,'restarted Redis')
            def completed_event():
                row=query('SELECT id,state,publish_attempts,completed_at FROM notification_events WHERE order_id=%s',(order_id,))[0]
                return row if row['state']=='completed' else None
            completed=wait_for(completed_event,'notification recovery',attempts=250)
            redis.xadd(clean_env['STREAM_NAME'],{'event_id':pending['id']});time.sleep(1.5)
            count=query('SELECT COUNT(*) n FROM notifications WHERE order_id=%s',(order_id,))[0]['n'];assert count==1
            report['redis_recovery']={'before':before,'completed':completed,'notification_count_after_duplicate':count,'real_process_restart':True}
            step('Restarting the owned MySQL/API/worker; comparing persisted stock, orders and notifications.')
            stop(worker_process);stop(api_process)
            before_restart=durable_snapshot()
            shutdown_env=os.environ.copy();shutdown_env['MYSQL_PWD']=root_password
            run([mysql_bin/'mysqladmin.exe','--host=127.0.0.1',f'--port={mysql_port}','--user=root','shutdown'],'mysql-shutdown',env=shutdown_env)
            mysql_process.wait(timeout=20)
            mysql_process=spawn(mysql_command,'mysql-restarted')
            def ready_mysql():
                with connect() as connection:return connection.open
            wait_for(ready_mysql,'restarted MySQL')
            after_restart=durable_snapshot();assert after_restart==before_restart
            api_process=spawn(api_command,'api-restarted',clean_env);worker_process=spawn(worker_command,'worker-restarted',clean_env)
            wait_for(lambda:client.get('/health/ready').status_code==200,'restarted clean API')
            assert client.get(f'/orders/{order_id}',headers=user_auth).status_code==200
            report['persistence']={'stock_orders_notifications_unchanged':True,'before':before_restart,'after':after_restart,'health_after_restart':200}
        report['docker']={'verified':False,'cli_available':bool(shutil.which('docker')),
                          'reason':'No Docker CLI/daemon available on this Windows host; native clean-room tests are not container evidence.'}
        report['https']={'verified':False,'reason':'No authorized remote host, domain or TLS deployment configuration was provided.'}
        report['passed']=True
        (evidence/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        step('PASS: clean dependency install, migrations, explicit administrator, browser flow, Redis recovery and native MySQL persistence.')
    finally:
        for process in reversed(processes):
            try:stop(process)
            except Exception:pass
        for handle in handles:handle.close()
        print('Owned clean-room processes stopped. Main CityLive services were not stopped.',flush=True)


if __name__=='__main__':
    main()
