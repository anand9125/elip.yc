"""Typed settings.

Load order, later wins: ``.env`` (shared secrets, may be absent), then
``.env.session`` (written by the orchestrator for each session), then real
environment variables. Both files live at the repository root.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
ENV_FILES = (REPO_ROOT / ".env", REPO_ROOT / ".env.session")

AppEnv = Literal["development", "test", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- application -------------------------------------------------------
    app_env: AppEnv = "development"
    public_name: str = "elip-yc"
    log_level: str = "INFO"
    log_format: Literal["json", "text"] = "json"

    # --- session (written to .env.session by the orchestrator) --------------
    db_name: str = "elip_dev"
    api_port: int = 8100
    web_port: int = 3100

    # --- database ----------------------------------------------------------
    db_host: str = "localhost"
    db_port: int = 5544
    db_user: str = "elip"
    db_password: SecretStr = SecretStr("elip")
    db_pool_size: int = 5
    db_max_overflow: int = 5

    # --- queue -------------------------------------------------------------
    worker_concurrency: int = 4

    # --- LLM (chat and structured output) ----------------------------------
    llm_provider: Literal["openai", "fake"] = "openai"
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    llm_model_smart: str = "gpt-6.2-sol"
    llm_model_fast: str = "gpt-6-luna"
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 3

    # --- embeddings --------------------------------------------------------
    embedding_provider: Literal["tei", "fake"] = "tei"
    embedding_url: str = "http://localhost:8544"
    embedding_api_key: SecretStr | None = None
    embedding_model: str = "Qwen/Qwen3-Embedding-0.6B"
    embedding_dim: int = 768
    embedding_version: str = "v1"
    embedding_timeout_seconds: float = 60.0
    embedding_max_chars: int = 12_000
    embedding_interactive_batch_size: int = 8
    embedding_interactive_window_ms: int = 5
    embedding_interactive_concurrency: int = 2
    embedding_interactive_queue_size: int = 256
    embedding_interactive_max_retries: int = 2
    embedding_bulk_batch_size: int = 32
    embedding_bulk_window_ms: int = 50
    embedding_bulk_concurrency: int = 2
    embedding_bulk_queue_size: int = 4096
    embedding_bulk_max_retries: int = 5

    # --- files and email ---------------------------------------------------
    file_store: Literal["local"] = "local"
    file_store_dir: Path = BACKEND_ROOT / ".data" / "files"
    email_sender: Literal["console"] = "console"
    email_from: str = "hello@elip-yc.local"

    # --- web and auth ------------------------------------------------------
    cors_origins: list[str] = Field(default_factory=list)
    dev_auth_enabled: bool = True

    @property
    def is_test(self) -> bool:
        return self.app_env == "test"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def database_name(self) -> str:
        """The database this process uses. Tests always get ``<DB_NAME>_test``."""
        return f"{self.db_name}_test" if self.is_test else self.db_name

    def _dsn(self, scheme: str, database: str) -> str:
        password = quote(self.db_password.get_secret_value(), safe="")
        user = quote(self.db_user, safe="")
        return f"{scheme}://{user}:{password}@{self.db_host}:{self.db_port}/{database}"

    @property
    def database_url(self) -> str:
        """SQLAlchemy URL (async psycopg driver)."""
        return self._dsn("postgresql+psycopg", self.database_name)

    @property
    def psycopg_dsn(self) -> str:
        """Plain libpq URL, for psycopg and the queue."""
        return self._dsn("postgresql", self.database_name)

    def database_url_for(self, database: str) -> str:
        return self._dsn("postgresql+psycopg", database)

    @property
    def allowed_origins(self) -> list[str]:
        if self.cors_origins:
            return self.cors_origins
        return [f"http://localhost:{self.web_port}", f"http://127.0.0.1:{self.web_port}"]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
