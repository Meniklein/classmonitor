from __future__ import annotations

import asyncio
import json
import re
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
import redis

from ..config import Settings

WEEKDAYS = [
    "Воскресенье",
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
]
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NUMBER_RE = re.compile(r"^\d+$")
_GROUPS_KEY = "classmonitor:schedule:groups"


class ScheduleUpstreamError(Exception):
    """Внешний API расписания недоступен или вернул невалидный ответ."""


def default_snapshot_path() -> Path:
    return Path(__file__).resolve().parents[3] / "server" / "schedule-captured.json"


def parse_schedule_query(
    group: str | None, day: str | None, week: str | None
) -> dict | None:
    """Проверить параметры дня. Возвращает запрос для внешнего API или None."""
    if not group or len(group) > 80 or week not in ("even", "odd"):
        return None
    if not day or not _DATE_RE.match(day):
        return None
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        return None
    if parsed.isoformat() != day:
        return None
    return {
        "group": group,
        "date": day,
        "week": week,
        "day": WEEKDAYS[(parsed.weekday() + 1) % 7],
    }


def normalize_groups(body: object) -> dict:
    if (
        not isinstance(body, dict)
        or not isinstance(body.get("groups"), list)
        or not all(isinstance(item, str) and item.strip() for item in body["groups"])
    ):
        raise ValueError("В ответе API отсутствует список названий групп.")
    return {"groups": list(dict.fromkeys(item.strip() for item in body["groups"]))}


def normalize_schedule(body: object) -> dict:
    if not isinstance(body, dict) or not isinstance(body.get("lessons"), list):
        raise ValueError("В ответе API отсутствует массив lessons.")
    lessons = []
    for lesson in body["lessons"]:
        if (
            not isinstance(lesson, dict)
            or not isinstance(lesson.get("subject"), str)
            or not lesson["subject"].strip()
        ):
            raise ValueError("В ответе API есть пара без названия предмета.")
        raw_number = lesson.get("display_number")
        number = None
        if raw_number is not None and _NUMBER_RE.match(str(raw_number)):
            number = int(str(raw_number))
        lessons.append(
            {
                "lessonNumber": number if number is not None and number > 0 else None,
                "displayNumber": str(raw_number) if raw_number is not None else "",
                "subject": lesson["subject"],
                "time": str(lesson.get("time") or ""),
                "teacher": str(lesson.get("teacher") or ""),
                "room": str(lesson.get("room") or ""),
            }
        )
    return {
        "type": body.get("type") if isinstance(body.get("type"), str) else "schedule",
        "lessons": lessons,
    }


def load_snapshot(path: str | Path | None = None) -> dict | None:
    snapshot_path = Path(path) if path else default_snapshot_path()
    try:
        data = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _snapshot_groups(snapshot: dict | None) -> dict | None:
    if snapshot is None:
        return None
    try:
        return normalize_groups(snapshot.get("groups"))
    except (ValueError, AttributeError):
        return None


def _snapshot_day(snapshot: dict | None, query: dict) -> dict | None:
    if snapshot is None:
        return None
    days = snapshot.get("days")
    if not isinstance(days, list):
        return None
    for item in days:
        if not isinstance(item, dict):
            continue
        if (
            item.get("group") == query["group"]
            and item.get("date") == query["date"]
            and item.get("week") == query["week"]
        ):
            try:
                return normalize_schedule(item.get("response"))
            except (ValueError, AttributeError):
                return None
    return None


def _day_key(group: str, day: str, week: str) -> str:
    return f"classmonitor:schedule:day:{quote(group, safe='')}:{day}:{week}"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class ScheduleService:
    """Расписание: живой API, кэш Redis, офлайн-снимок только в offline-режиме."""

    def __init__(
        self,
        settings: Settings,
        redis_client: redis.Redis,
        *,
        snapshot: dict | None = None,
        snapshot_loaded: bool = False,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings
        self._redis = redis_client
        self._snapshot = snapshot
        self._snapshot_loaded = snapshot_loaded
        self._http_client = http_client

    def _snapshot_data(self) -> dict | None:
        if not self._snapshot_loaded:
            path = self._settings.schedule_snapshot_path or None
            self._snapshot = load_snapshot(path)
            self._snapshot_loaded = True
        return self._snapshot

    def _snapshot_at(self) -> str | None:
        snapshot = self._snapshot_data()
        if isinstance(snapshot, dict) and isinstance(snapshot.get("snapshotAt"), str):
            return snapshot["snapshotAt"]
        return None

    def _cache_get(self, key: str) -> dict | None:
        try:
            raw = self._redis.get(key)
        except Exception:
            return None
        if not isinstance(raw, (str, bytes, bytearray)):
            return None
        try:
            payload = json.loads(raw)
        except ValueError:
            return None
        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("data"), dict)
            or not isinstance(payload.get("synced_at"), str)
        ):
            return None
        return payload

    def _cache_put(self, key: str, data: dict, synced_at: str) -> None:
        with suppress(Exception):
            self._redis.set(
                key, json.dumps({"data": data, "synced_at": synced_at}, ensure_ascii=False)
            )

    async def _fetch_upstream(self, path: str, query: dict | None = None) -> dict:
        base = self._settings.schedule_api_base.rstrip("/")
        url = f"{base}/{'get_groups' if path == 'groups' else 'get_schedule'}"
        params = None
        if query is not None:
            params = {
                "group": query["group"],
                "week": query["week"],
                "day": query["day"],
                "date": query["date"][8:] + "." + query["date"][5:7],
            }
        try:
            if self._http_client is not None:
                response = await self._http_client.get(url, params=params)
            else:
                async with httpx.AsyncClient(
                    timeout=self._settings.schedule_timeout_seconds
                ) as client:
                    response = await client.get(url, params=params)
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise ScheduleUpstreamError("API расписания недоступен.") from exc
        if response.status_code >= 400:
            raise ScheduleUpstreamError(
                f"API расписания вернул HTTP {response.status_code}."
            )
        try:
            return response.json()
        except ValueError as exc:
            raise ScheduleUpstreamError("API расписания вернул невалидный ответ.") from exc

    @staticmethod
    def _with_source(data: dict, source: str, synced_at: str | None) -> dict:
        return {**data, "source": source, "syncedAt": synced_at, "snapshotAt": synced_at}

    async def get_groups(self) -> dict:
        if self._settings.schedule_offline:
            snapshot_data = _snapshot_groups(self._snapshot_data())
            if snapshot_data is not None:
                return self._with_source(snapshot_data, "snapshot", self._snapshot_at())
            cached = self._cache_get(_GROUPS_KEY)
            if cached is not None:
                return self._with_source(cached["data"], "cache", cached["synced_at"])
            raise ScheduleUpstreamError(
                "API расписания недоступен. Для этой группы нет офлайн-снимка."
            )
        try:
            data = normalize_groups(await self._fetch_upstream("groups"))
        except (ScheduleUpstreamError, ValueError):
            cached = self._cache_get(_GROUPS_KEY)
            if cached is not None:
                return self._with_source(cached["data"], "cache", cached["synced_at"])
            raise ScheduleUpstreamError("API расписания недоступен.") from None
        synced_at = _now_iso()
        self._cache_put(_GROUPS_KEY, data, synced_at)
        return self._with_source(data, "live", synced_at)

    async def get_day(self, query: dict) -> dict:
        key = _day_key(query["group"], query["date"], query["week"])
        if self._settings.schedule_offline:
            snapshot_data = _snapshot_day(self._snapshot_data(), query)
            if snapshot_data is not None:
                return self._with_source(snapshot_data, "snapshot", self._snapshot_at())
            cached = self._cache_get(key)
            if cached is not None:
                return self._with_source(cached["data"], "cache", cached["synced_at"])
            raise ScheduleUpstreamError(
                "API расписания недоступен. Для этой группы, даты и чётности нет офлайн-снимка."
            )
        try:
            data = normalize_schedule(await self._fetch_upstream("day", query))
        except (ScheduleUpstreamError, ValueError):
            cached = self._cache_get(key)
            if cached is not None:
                return self._with_source(cached["data"], "cache", cached["synced_at"])
            raise ScheduleUpstreamError("API расписания недоступен.") from None
        synced_at = _now_iso()
        self._cache_put(key, data, synced_at)
        return self._with_source(data, "live", synced_at)

    async def get_subjects(self, group: str) -> dict:
        """Все предметы группы из её расписания: 7 дней × чётная/нечётная неделя."""
        today = datetime.now(ZoneInfo("Europe/Moscow")).date()
        monday = today - timedelta(days=today.weekday())
        current_parity = "even" if today.isocalendar().week % 2 == 0 else "odd"
        other_parity = "odd" if current_parity == "even" else "even"
        queries = []
        for offset in range(14):
            day = monday + timedelta(days=offset)
            week = current_parity if offset < 7 else other_parity
            query = parse_schedule_query(group, day.isoformat(), week)
            if query is not None:
                queries.append(query)
        results = await asyncio.gather(
            *(self.get_day(query) for query in queries), return_exceptions=True
        )
        subjects: set[str] = set()
        successes = 0
        for result in results:
            if isinstance(result, BaseException):
                continue
            successes += 1
            for lesson in result.get("lessons", []):
                subject = str(lesson.get("subject") or "").strip()
                if subject:
                    subjects.add(subject)
        if successes == 0:
            raise ScheduleUpstreamError("API расписания недоступен.")
        return {
            "group": group,
            "subjects": sorted(subjects, key=str.casefold),
        }