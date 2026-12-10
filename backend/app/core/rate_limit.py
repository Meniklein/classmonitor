from __future__ import annotations

import hashlib
from contextlib import suppress

import redis

from .errors import ApiError


def _key(scope: str, identifier: str) -> str:
    digest = hashlib.sha256(identifier.encode("utf-8")).hexdigest()
    return f"classmonitor:rate-limit:{scope}:{digest}"


def _count(redis_client: redis.Redis, key: str) -> int:
    try:
        raw = redis_client.get(key)
        return int(str(raw)) if raw is not None else 0
    except Exception:
        return 0


def assert_not_rate_limited(
    redis_client: redis.Redis, scope: str, identifier: str, limit: int, message: str
) -> None:
    if _count(redis_client, _key(scope, identifier)) >= limit:
        raise ApiError(status_code=429, code="rate_limited", message=message)


def record_failure(
    redis_client: redis.Redis, scope: str, identifier: str, window_seconds: int
) -> None:
    key = _key(scope, identifier)
    with suppress(Exception):
        redis_client.setex(key, window_seconds, str(_count(redis_client, key) + 1))


def clear_failures(redis_client: redis.Redis, scope: str, identifier: str) -> None:
    with suppress(Exception):
        redis_client.delete(_key(scope, identifier))
