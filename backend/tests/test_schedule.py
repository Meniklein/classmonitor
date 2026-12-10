from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.schedule import get_schedule_service
from app.config import Settings
from app.core.schedule import ScheduleService
from app.main import create_app

GROUPS = {"groups": ["Ф-202", "Ф-203"]}
REPLACEMENTS = {
    "type": "replacements",
    "lessons": [
        {
            "display_number": "2",
            "time": "09.45-11.20",
            "subject": "Пр. Экономика организации",
            "teacher": "Боровская Ю.В",
            "room": "дист",
        },
        {
            "display_number": "3",
            "time": "11.50-13.25",
            "subject": "Пр. Экономика организации",
            "teacher": "Боровская Ю.В",
            "room": "дист",
        },
        {
            "display_number": "4",
            "time": "13.35-15.10",
            "subject": "Информационные технологии в профессиональной деятельности",
            "teacher": "Барткулашвили Д.М.",
            "room": "дист210",
        },
    ],
}
REGULAR = {
    "type": "regular",
    "lessons": [
        {
            "display_number": "2",
            "time": "09.45-11.20",
            "subject": "Экономика организации",
            "teacher": "Боровская Ю.В.",
            "room": "4.05",
        },
        {
            "display_number": "3",
            "time": "11.50-13.25",
            "subject": "Физическая культура",
            "teacher": "Мангасарян Д.А.",
            "room": "сз тр3",
        },
    ],
}
EMPTY = {"type": "regular", "lessons": []}
SNAPSHOT = {
    "source": "snapshot",
    "snapshotAt": "2026-12-10",
    "groups": GROUPS,
    "days": [
        {"group": "Ф-202", "date": "2026-12-10", "week": "even", "response": REPLACEMENTS},
        {"group": "Ф-202", "date": "2026-12-11", "week": "even", "response": REGULAR},
        {"group": "Ф-202", "date": "2026-12-13", "week": "even", "response": EMPTY},
    ],
}
DAY_URL = "/api/schedule/day?group=Ф-202&week=even&date=2026-12-10"


class FakeRedis:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self._data.get(key)

    def set(self, key: str, value: str) -> bool:
        self._data[key] = value
        return True

    def setex(self, key: str, _ttl: int, value: str) -> None:
        self._data[key] = value

    def delete(self, key: str) -> None:
        self._data.pop(key, None)


def _make_client(offline: bool = False, snapshot: dict | None = None):
    fake = FakeRedis()
    state = {"fail": False, "invalid": False, "calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if state["fail"]:
            raise httpx.ConnectError("upstream unavailable", request=request)
        if "get_groups" in request.url.path:
            body = {"groups": "not-a-list"} if state["invalid"] else GROUPS
            return httpx.Response(200, json=body)
        assert request.url.params.get("group") == "Ф-202"
        assert request.url.params.get("week") in ("even", "odd")
        assert request.url.params.get("day")
        assert request.url.params.get("date")
        if state["invalid"]:
            return httpx.Response(200, json={"lessons": "not-a-list"})
        return httpx.Response(200, json=REPLACEMENTS)

    transport = httpx.MockTransport(handler)
    settings = Settings(schedule_offline=offline)
    service = ScheduleService(
        settings,
        fake,  # type: ignore[arg-type]
        snapshot=snapshot,
        snapshot_loaded=snapshot is not None,
        http_client=httpx.AsyncClient(transport=transport),
    )
    app = create_app()
    app.dependency_overrides[get_schedule_service] = lambda: service
    return TestClient(app), fake, state


def test_live_groups_and_replacements_day() -> None:
    client, _fake, _state = _make_client()
    groups = client.get("/api/schedule/groups")
    assert groups.status_code == 200
    assert groups.json()["groups"] == ["Ф-202", "Ф-203"]
    assert groups.json()["source"] == "live"
    assert groups.json()["syncedAt"]
    response = client.get(DAY_URL)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "live"
    assert body["type"] == "replacements"
    assert [lesson["lessonNumber"] for lesson in body["lessons"]] == [2, 3, 4]

def test_live_subjects_collects_unique_subjects_from_group_schedule() -> None:
    client, _fake, state = _make_client()
    response = client.get("/api/schedule/subjects?group=Ф-202")
    assert response.status_code == 200
    assert response.json() == {
        "group": "Ф-202",
        "subjects": [
            "Информационные технологии в профессиональной деятельности",
            "Пр. Экономика организации",
        ],
    }
    assert state["calls"] == 14
    assert client.get("/api/schedule/subjects").status_code == 400


def test_regular_and_empty_day_from_snapshot_dates() -> None:
    client, _fake, _state = _make_client(offline=True, snapshot=SNAPSHOT)
    regular = client.get("/api/schedule/day?group=Ф-202&week=even&date=2026-12-11")
    assert regular.status_code == 200
    assert regular.json()["type"] == "regular"
    assert len(regular.json()["lessons"]) == 2
    empty = client.get("/api/schedule/day?group=Ф-202&week=even&date=2026-12-13")
    assert empty.status_code == 200
    assert empty.json()["lessons"] == []


@pytest.mark.parametrize(
    "url",
    [
        "/api/schedule/day?group=Ф-202&week=even&date=2026-02-31",
        "/api/schedule/day?group=Ф-202&date=2026-12-10",
        "/api/schedule/day?week=even&date=2026-12-10",
        "/api/schedule/day?group=Ф-202&week=weekly&date=2026-12-10",
    ],
)
def test_invalid_day_query_returns_400(url: str) -> None:
    client, _fake, _state = _make_client()
    response = client.get(url)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_schedule_query"


def test_cache_fallback_when_upstream_fails() -> None:
    client, _fake, state = _make_client()
    live_groups = client.get("/api/schedule/groups").json()
    live_day = client.get(DAY_URL).json()
    state["fail"] = True
    cached_groups = client.get("/api/schedule/groups")
    assert cached_groups.status_code == 200
    assert cached_groups.json()["source"] == "cache"
    assert cached_groups.json()["syncedAt"] == live_groups["syncedAt"]
    cached_day = client.get(DAY_URL)
    assert cached_day.status_code == 200
    assert cached_day.json()["source"] == "cache"
    assert cached_day.json()["syncedAt"] == live_day["syncedAt"]
    assert cached_day.json()["type"] == "replacements"


def test_upstream_unavailable_without_cache_returns_503() -> None:
    client, _fake, state = _make_client()
    state["fail"] = True
    assert client.get("/api/schedule/groups").status_code == 503
    assert client.get(DAY_URL).status_code == 503
    assert client.get("/api/schedule/groups").json()["error"]["code"] == "schedule_unavailable"


def test_invalid_upstream_response_falls_back_to_cache() -> None:
    client, _fake, state = _make_client()
    assert client.get(DAY_URL).status_code == 200
    state["invalid"] = True
    cached = client.get(DAY_URL)
    assert cached.status_code == 200
    assert cached.json()["source"] == "cache"
    assert cached.json()["type"] == "replacements"


def test_invalid_upstream_response_without_cache_returns_503() -> None:
    client, _fake, state = _make_client()
    state["invalid"] = True
    assert client.get("/api/schedule/groups").status_code == 503
    assert client.get(DAY_URL).status_code == 503


def test_offline_snapshot_never_calls_upstream() -> None:
    client, _fake, state = _make_client(offline=True, snapshot=SNAPSHOT)
    groups = client.get("/api/schedule/groups")
    assert groups.status_code == 200
    assert groups.json()["source"] == "snapshot"
    assert groups.json()["snapshotAt"] == "2026-12-10"
    assert groups.json()["groups"] == ["Ф-202", "Ф-203"]
    day = client.get(DAY_URL)
    assert day.status_code == 200
    assert day.json()["source"] == "snapshot"
    assert day.json()["type"] == "replacements"
    assert state["calls"] == 0


def test_offline_snapshot_missing_day_returns_503() -> None:
    client, _fake, _state = _make_client(offline=True, snapshot=SNAPSHOT)
    response = client.get("/api/schedule/day?group=Ф-202&week=even&date=2025-12-10")
    assert response.status_code == 503