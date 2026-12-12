from functools import lru_cache
from pydantic import Field, model_validator
from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    database_url: str = 'mysql+pymysql://cityhub:CHANGE_ME@127.0.0.1:13306/cityhub?charset=utf8mb4'
    redis_url: str = 'redis://127.0.0.1:16379/0'
    session_secret: str = ''
    demo_password: str = ''
    environment: Literal['development', 'test', 'production'] = 'production'
    demo_seed_enabled: bool = False
    session_ttl_seconds: int = Field(28800, ge=60, le=604800)
    login_failure_limit: int = Field(5, ge=1)
    login_window_seconds: int = Field(900, ge=1)
    cache_ttl: int = Field(60, ge=1)
    cache_prefix: str = 'cityhub:shop:v1'
    cache_delete_retry_seconds: int = Field(2, ge=1, le=300)
    cache_delete_retry_max_seconds: int = Field(30, ge=1, le=3600)
    claim_rate_enabled: bool = True
    claim_rate_limit: int = Field(5, ge=1, le=10000)
    claim_rate_window_seconds: int = Field(10, ge=1, le=3600)
    claim_rate_prefix: str = 'citylive:claim:rate:v1'
    stream_name: str = 'cityhub:notifications:v1'
    stream_group: str = 'notification-workers'
    worker_poll_seconds: float = Field(1, gt=0)
    redelivery_seconds: int = Field(30, ge=1)
    max_delivery_attempts: int = Field(3, ge=1)

    @model_validator(mode='after')
    def production_has_no_demo_seed(self):
        if self.environment == 'production' and self.demo_seed_enabled:
            raise ValueError('Production must set DEMO_SEED_ENABLED=false')
        return self


@lru_cache
def settings():
    return Settings()
