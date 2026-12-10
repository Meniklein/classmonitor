from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки backend. Секреты — только через переменные окружения."""

    model_config = SettingsConfigDict(
        env_prefix="RADAR_",
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ClassMonitor API"
    environment: str = "development"
    debug: bool = False
    log_level: str = "INFO"
    host: str = "127.0.0.1"
    port: int = 8001
    database_url: str = "postgresql+psycopg://radar:radar@127.0.0.1:5433/radar"
    redis_url: str = "redis://127.0.0.1:6380/0"
    api_prefix: str = "/api"
    session_cookie_name: str = "classmonitor_session"
    csrf_cookie_name: str = "classmonitor_csrf"
    csrf_header_name: str = "X-CSRF-Token"
    session_ttl_seconds: int = 43200
    invite_ttl_days: int = 7
    login_max_failures: int = 10
    login_failure_window_seconds: int = 900
    invite_max_failures: int = 10
    invite_failure_window_seconds: int = 900

    schedule_api_base: str = "https://rasp.br.ru.net/api/v1"
    schedule_timeout_seconds: float = 3.5
    schedule_offline: bool = False
    schedule_snapshot_path: str = ""

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()