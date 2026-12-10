from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from ..config import Settings, get_settings
from ..db import check_database, check_redis

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "classmonitor-api"}


@router.get("/ready")
def readiness(settings: Settings = Depends(get_settings)) -> JSONResponse:
    database_ok = check_database(settings)
    redis_ok = check_redis(settings)
    checks = {
        "database": "ok" if database_ok else "unavailable",
        "redis": "ok" if redis_ok else "unavailable",
    }
    status = "ok" if database_ok and redis_ok else "unavailable"
    return JSONResponse(
        status_code=200 if status == "ok" else 503,
        content={"status": status, "checks": checks},
    )