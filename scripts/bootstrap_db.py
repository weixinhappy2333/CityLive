"""For an isolated --initialize-insecure MySQL instance only, never existing services."""
from pathlib import Path
import os
import secrets
import pymysql
from dotenv import dotenv_values

root = Path(__file__).resolve().parents[1]
os.chdir(root)
env = dotenv_values(root / '.env')
if not env:
    password = secrets.token_urlsafe(24)
    values = dotenv_values(root / '.env.example')
    values.update(DATABASE_URL=f'mysql+pymysql://cityhub:{password}@127.0.0.1:13306/cityhub?charset=utf8mb4',
                  MYSQL_PASSWORD=password, MYSQL_ROOT_PASSWORD=secrets.token_urlsafe(24),
                  SESSION_SECRET=secrets.token_urlsafe(48), MCP_ACCESS_TOKEN=secrets.token_urlsafe(32),
                  DEMO_PASSWORD=secrets.token_urlsafe(12))
    (root / '.env').write_text(''.join(f'{k}={v or ""}\n' for k, v in values.items()), encoding='utf-8')
    env = values
if 'MYSQL_PASSWORD' not in env:
    raise RuntimeError('Run python -m scripts.create_env first')

try:
    connection = pymysql.connect(host='127.0.0.1', port=13306, user='root', password=env['MYSQL_ROOT_PASSWORD'], connect_timeout=3)
except pymysql.err.OperationalError:
    connection = pymysql.connect(host='127.0.0.1', port=13306, user='root', password='', connect_timeout=3)
with connection:
    with connection.cursor() as cursor:
        for name in ('cityhub', 'cityhub_test'):
            cursor.execute(f'CREATE DATABASE IF NOT EXISTS {name} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci')
        cursor.execute("CREATE USER IF NOT EXISTS 'cityhub'@'%%' IDENTIFIED BY %s", (env['MYSQL_PASSWORD'],))
        cursor.execute("GRANT ALL ON cityhub.* TO 'cityhub'@'%'")
        cursor.execute("GRANT ALL ON cityhub_test.* TO 'cityhub'@'%'")
        cursor.execute("ALTER USER 'root'@'localhost' IDENTIFIED BY %s", (env['MYSQL_ROOT_PASSWORD'],))
    connection.commit()
print('Isolated MySQL: cityhub + cityhub_test ready; credentials saved only in ignored .env')
