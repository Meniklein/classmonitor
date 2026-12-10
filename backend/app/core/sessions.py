from __future__ import annotations

import json
import secrets
import uuid

import redis

SESSION_KEY_PREFIX = "classmonitor:session:"


def create_session(
    redis_client: redis.Redis, user_id: uuid.UUID, ttl_seconds: int
) -> tuple[str, str]:
    """Создать серверную сессию. Возвращает (session_id, csrf_token)."""

    session_id = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    payload = {"user_id": str(user_id), "csrf_token": csrf_token}
    redis_client.setex(f"{SESSION_KEY_PREFIX}{session_id}", ttl_seconds, json.dumps(payload))
    return session_id, csrf_token


def get_session(redis_client: redis.Redis, session_id: str | None) -> dict | None:
    if not session_id:
        return None
    raw = redis_client.get(f"{SESSION_KEY_PREFIX}{session_id}")
    if not isinstance(raw, (str, bytes, bytearray)):
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def delete_session(redis_client: redis.Redis, session_id: str | None) -> None:
    if session_id:
        redis_client.delete(f"{SESSION_KEY_PREFIX}{session_id}")