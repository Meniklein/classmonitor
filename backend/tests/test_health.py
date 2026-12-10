from __future__ import annotations

from fastapi.testclient import TestClient

import app.api.health as health_module
from app.main import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_health_returns_ok() -> None:
    response = _client().get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "classmonitor-api"}


def test_ready_returns_ok_when_dependencies_available(monkeypatch) -> None:
    monkeypatch.setattr(health_module, "check_database", lambda settings=None: True)
    monkeypatch.setattr(health_module, "check_redis", lambda settings=None: True)
    response = _client().get("/api/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"database": "ok", "redis": "ok"},
    }


def test_ready_returns_503_when_database_unavailable(monkeypatch) -> None:
    monkeypatch.setattr(health_module, "check_database", lambda settings=None: False)
    monkeypatch.setattr(health_module, "check_redis", lambda settings=None: True)
    response = _client().get("/api/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"
    assert response.json()["checks"]["database"] == "unavailable"


def test_ready_returns_503_when_redis_unavailable(monkeypatch) -> None:
    monkeypatch.setattr(health_module, "check_database", lambda settings=None: True)
    monkeypatch.setattr(health_module, "check_redis", lambda settings=None: False)
    response = _client().get("/api/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["redis"] == "unavailable"