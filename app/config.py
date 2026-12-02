from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    database_url: str = 'mysql+pymysql://cityhub:CHANGE_ME@127.0.0.1:13306/cityhub?charset=utf8mb4'
    redis_url: str = 'redis://127.0.0.1:16379/0'
    session_secret: str = ''
    demo_password: str = ''
    cache_ttl: int = Field(60, ge=1)
    cache_prefix: str = 'cityhub:shop:v1'
    stream_name: str = 'cityhub:notifications:v1'
    stream_group: str = 'notification-workers'
    worker_poll_seconds: float = Field(1, gt=0)
    redelivery_seconds: int = Field(30, ge=1)
    max_delivery_attempts: int = Field(3, ge=1)


@lru_cache
def settings():
    return Settings()
