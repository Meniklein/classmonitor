from __future__ import annotations

from contextlib import suppress

import redis
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import Settings, get_settings
from .models import Base

__all__ = [
    "Base",
    "check_database",
    "check_redis",
    "close_connections",
    "get_db",
    "get_engine",
    "get_redis_client",
    "get_session_factory",
]

_engine: Engine | None = None
_redis_client: redis.Redis | None = None


def get_session_factory(settings: Settings | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(settings), autoflush=False, expire_on_commit=False)


def get_db(settings: Settings | None = None):
    """Зависимость FastAPI: сессия SQLAlchemy на один запрос."""
    session = get_session_factory(settings)()
    try:
        yield session
    finally:
        session.close()


def get_engine(settings: Settings | None = None) -> Engine:
    global _engine
    if _engine is None:
        settings = settings or get_settings()
        _engine = create_engine(
            settings.database_url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            connect_args={"connect_timeout": 2},
        )
    return _engine


def get_redis_client(settings: Settings | None = None) -> redis.Redis:
    global _redis_client
    if _redis_client is None:
        settings = settings or get_settings()
        _redis_client = redis.Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=2,
            socket_timeout=2,
            decode_responses=True,
        )
    return _redis_client


def check_database(settings: Settings | None = None) -> bool:
    try:
        with get_engine(settings).connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def check_redis(settings: Settings | None = None) -> bool:
    try:
        return bool(get_redis_client(settings).ping())
    except Exception:
        return False


def close_connections() -> None:
    global _engine, _redis_client
    if _redis_client is not None:
        with suppress(Exception):
            _redis_client.close()
        _redis_client = None
    if _engine is not None:
        _engine.dispose()
        _engine = None