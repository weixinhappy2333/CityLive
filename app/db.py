from datetime import datetime, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from app.config import settings


def now():
    # DB stores naive UTC; API serializes an explicit Z suffix.
    # Schema DATETIME has second precision. Floor here so MySQL's fractional
    # rounding cannot move a freshly queued event's due time into the future.
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


class Base(DeclarativeBase):
    pass


engine = create_engine(settings().database_url, pool_pre_ping=True, pool_recycle=1800,
                       connect_args={'connect_timeout': 3})
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_db():
    with SessionLocal() as db:
        yield db
