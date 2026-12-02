"""Generate local demo credentials once; never print secrets."""
from pathlib import Path
import secrets
from dotenv import dotenv_values


def main():
    root=Path(__file__).resolve().parents[1]
    example=dotenv_values(root/'.env.example')
    existing=dotenv_values(root/'.env')
    if not existing:
        db_password=secrets.token_urlsafe(24)
        existing={'MYSQL_PASSWORD':db_password,'MYSQL_ROOT_PASSWORD':secrets.token_urlsafe(32),
                  'DATABASE_URL':f'mysql+pymysql://cityhub:{db_password}@127.0.0.1:13306/cityhub?charset=utf8mb4',
                  'SESSION_SECRET':secrets.token_urlsafe(48),'DEMO_PASSWORD':secrets.token_urlsafe(12)}
    # Preserve existing credentials while dropping excluded feature configuration.
    merged={key:existing.get(key,value) for key,value in example.items()}
    merged['TEST_DATABASE_URL']=existing.get('TEST_DATABASE_URL') or merged['DATABASE_URL'].replace('/cityhub?','/cityhub_test?')
    (root/'.env').write_text(''.join(f'{k}={v or ""}\n' for k,v in merged.items()),encoding='utf-8')
    (root/'DEMO_ACCESS.md').write_text('# 本机演示登录\n\n仅供本人本机使用，已排除 Git。\n\n'
        '账号：`alice`、`bob`（普通用户），`admin`（事件管理）。\n\n'
        f'上述演示账号密码：`{merged["DEMO_PASSWORD"]}`\n\n'
        '网页：http://127.0.0.1:15173\n',encoding='utf-8')
    print('Local .env and ignored DEMO_ACCESS.md are ready; secrets not printed.')


if __name__=='__main__':main()
