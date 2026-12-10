from __future__ import annotations

import redis
from fastapi import APIRouter, Depends, Query

from ..config import Settings, get_settings
from ..core.auth import get_redis
from ..core.errors import ApiError
from ..core.schedule import ScheduleService, ScheduleUpstreamError, parse_schedule_query

router = APIRouter(tags=["schedule"])


def get_schedule_service(
    settings: Settings = Depends(get_settings),
    redis_client: redis.Redis = Depends(get_redis),
) -> ScheduleService:
    return ScheduleService(settings, redis_client)


@router.get("/schedule/groups")
async def get_schedule_groups(
    service: ScheduleService = Depends(get_schedule_service),
) -> dict:
    try:
        return await service.get_groups()
    except ScheduleUpstreamError as exc:
        raise ApiError(
            status_code=503, code="schedule_unavailable", message=str(exc)
        ) from exc


@router.get("/schedule/subjects")
async def get_schedule_subjects(
    group: str | None = Query(default=None),
    service: ScheduleService = Depends(get_schedule_service),
) -> dict:
    name = group.strip() if group else ""
    if not name or len(name) > 80:
        raise ApiError(
            status_code=400,
            code="invalid_schedule_query",
            message="Укажите группу.",
        )
    try:
        return await service.get_subjects(name)
    except ScheduleUpstreamError as exc:
        raise ApiError(
            status_code=503, code="schedule_unavailable", message=str(exc)
        ) from exc



@router.get("/schedule/day")
async def get_schedule_day(
    group: str | None = Query(default=None),
    date: str | None = Query(default=None),
    week: str | None = Query(default=None),
    service: ScheduleService = Depends(get_schedule_service),
) -> dict:
    query = parse_schedule_query(group.strip() if group else None, date, week)
    if query is None:
        raise ApiError(
            status_code=400,
            code="invalid_schedule_query",
            message="Укажите группу, полную календарную дату и чётность недели.",
        )
    try:
        return await service.get_day(query)
    except ScheduleUpstreamError as exc:
        raise ApiError(
            status_code=503, code="schedule_unavailable", message=str(exc)
        ) from exc