"""Settings for the digest, read from the environment (``DIGEST_*``)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class DigestConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DIGEST_", extra="ignore")

    # Matches in one digest, at most.
    max_matches: int = Field(default=3, ge=1, le=20)
    default_hour: int = Field(default=7, ge=0, le=23)
    # The scheduler runs every 15 minutes; each person's task starts at a fixed
    # offset inside this window (from a hash of the profile id) to spread load.
    spread_seconds: int = Field(default=840, ge=0)
    # Rows the scheduler handles per batch, and a digest older than this many
    # hours (the worker was down) is skipped rather than sent late.
    batch_size: int = Field(default=500, ge=1)
    stale_hours: int = Field(default=12, ge=1)
    tick_cron: str = "*/15 * * * *"


@lru_cache(maxsize=1)
def get_digest_config() -> DigestConfig:
    return DigestConfig()
