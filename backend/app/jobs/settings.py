"""Settings for the jobs module, read from the environment (``JOBS_*``)."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class JobsSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JOBS_", extra="ignore")

    # Boards fetched at the same time, and enrichment calls in flight at once.
    board_concurrency: int = 6
    enrich_concurrency: int = 16
    # Embed changed jobs during ingestion. Off when no embedding server can keep up;
    # the backfill then embeds them later.
    embed_on_ingest: bool = True
    embed_batch: int = 64
    # Stop enriching once the enrichment calls recorded in llm_calls cost this much (USD).
    enrich_budget_usd: float | None = None
    # The scheduled refresh (cron, UTC).
    refresh_cron: str = "0 */6 * * *"


@lru_cache
def get_jobs_settings() -> JobsSettings:
    return JobsSettings()
