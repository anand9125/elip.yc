"""Settings for introductions. Every value can be set with an ``INTRO_`` variable."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class IntroSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="INTRO_", extra="ignore")

    expiry_days: int = 14  # a request with no reply expires after this
    max_open_per_org: int = 50  # open requests one organization may have at once
    max_open_per_role: int = 20  # open requests on one role at once
    max_per_person_per_org: int = 2  # requests to one person from one organization ...
    per_person_window_days: int = 90  # ... in this many days
    note_max_chars: int = 500
    reason_max_chars: int = 1000
    expire_cron: str = "*/15 * * * *"


@lru_cache(maxsize=1)
def get_intro_settings() -> IntroSettings:
    return IntroSettings()
