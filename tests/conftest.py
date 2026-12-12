import os
import uuid
import pytest
from dotenv import dotenv_values

values=dotenv_values('.env')
os.environ['ENVIRONMENT']='test'
os.environ['DEMO_SEED_ENABLED']='true'
os.environ['DATABASE_URL']=os.environ.get('TEST_DATABASE_URL') or values.get('TEST_DATABASE_URL') or values['DATABASE_URL'].replace('/cityhub?', '/cityhub_test?')
os.environ['CACHE_PREFIX']='cityhub:test:shop'
os.environ['CLAIM_RATE_PREFIX']='citylive:test:claim:rate:'+uuid.uuid4().hex
os.environ['STREAM_NAME']='cityhub:test:notifications:'+uuid.uuid4().hex
os.environ['STREAM_GROUP']='test-notification-workers'

from app.db import engine, SessionLocal
from app.config import settings
from app.api import app
from fastapi.testclient import TestClient


@pytest.fixture(scope='session',autouse=True)
def database():
    assert engine.url.database=='cityhub_test','Refuse reset outside dedicated cityhub_test database'
    from sqlalchemy import MetaData, text
    # Reflect legacy tables too: first migration may have created them in an interrupted run.
    metadata=MetaData();metadata.reflect(engine);metadata.drop_all(engine)
    from alembic import command
    from alembic.config import Config
    command.upgrade(Config('alembic.ini'),'head')
    from scripts.seed import seed
    seed()
    yield
    from app.services import redis_client
    redis_client().delete(settings().stream_name)
    for key in redis_client().scan_iter(settings().cache_prefix+':*'):
        redis_client().delete(key)
    for key in redis_client().scan_iter(settings().claim_rate_prefix+':*'):
        redis_client().delete(key)


@pytest.fixture
def db():
    with SessionLocal() as session:yield session


@pytest.fixture
def client():
    from app.services import redis_client
    for key in redis_client().scan_iter(settings().claim_rate_prefix+':*'):
        redis_client().delete(key)
    with TestClient(app) as c:yield c


@pytest.fixture
def alice(client):
    response=client.post('/auth/login',json={'username':'alice','password':settings().demo_password})
    assert response.status_code==200
    return {'Authorization':'Bearer '+response.json()['access_token']}
