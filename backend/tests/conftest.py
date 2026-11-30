"""Test setup.

The suite runs against ``<DB_NAME>_test`` (never the development database),
on the fake LLM and embedding provider, with no keys and no network. The test
database is dropped, created and migrated once per run.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterator, Iterator

# Settings are read at import time by some modules, so set the environment first.
os.environ["APP_ENV"] = "test"
os.environ["LLM_PROVIDER"] = "fake"
os.environ["EMBEDDING_PROVIDER"] = "fake"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ.pop("OPENAI_API_KEY", None)
os.environ.setdefault("FILE_STORE_DIR", tempfile.mkdtemp(prefix="elip-test-files-"))

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import db_admin
from app.core.config import Settings, get_settings
from app.core.db import dispose_engine, get_engine, get_sessionmaker
from app.llm import gateway
from app.models import Base


@pytest.fixture(scope="session")
def settings() -> Settings:
    settings = get_settings()
    assert settings.is_test
    assert settings.database_name.endswith("_test")
    return settings


@pytest.fixture(scope="session", autouse=True)
def _test_database(settings: Settings) -> None:
    """A fresh, migrated test database for the run."""
    db_admin.drop_database(settings.database_name)
    db_admin.migrate(settings.database_name)


@pytest.fixture(scope="session", autouse=True)
async def _engine(_test_database: None) -> AsyncIterator[None]:
    yield
    await dispose_engine()


_TABLES = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)


async def truncate_all() -> None:
    async with get_engine().begin() as conn:
        await conn.execute(text(f"TRUNCATE {_TABLES}, procrastinate_jobs RESTART IDENTITY CASCADE"))


@pytest.fixture
async def db(_engine: None) -> AsyncIterator[AsyncSession]:
    """A session on the test database. Every table is emptied after the test."""
    async with get_sessionmaker()() as session:
        yield session
    await truncate_all()


@pytest.fixture(autouse=True)
def _company_access_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's .env may relax company access; tests start from the defaults."""
    monkeypatch.setattr(get_settings(), "company_auto_approve", False)
    monkeypatch.setattr(get_settings(), "company_require_work_email", True)


@pytest.fixture(autouse=True)
def _reset_llm() -> Iterator[None]:
    """Each test starts with a clean fake provider and the configured backends."""
    gateway.fake_llm.reset()
    gateway.set_chat_provider(None)
    gateway.set_embedding_backend(None)
    yield
    gateway.fake_llm.reset()
    gateway.set_chat_provider(None)
    gateway.set_embedding_backend(None)


@pytest.fixture(autouse=True)
def _reset_rate_limits() -> Iterator[None]:
    """The in-memory abuse limits (app.core.ratelimit) start empty in every test (L3)."""
    from app.core import ratelimit

    ratelimit.reset_all()
    yield
    ratelimit.reset_all()


@pytest.fixture
async def client(db: AsyncSession) -> AsyncIterator[httpx.AsyncClient]:
    """An HTTP client wired straight to the app (no server, no network)."""
    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
