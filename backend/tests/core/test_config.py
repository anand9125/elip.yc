from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import ENV_FILES, REPO_ROOT, Settings

SESSION_VARS = ("DB_NAME", "API_PORT", "WEB_PORT", "APP_ENV", "LLM_MODEL_SMART", "PUBLIC_NAME")


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in SESSION_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def _files(tmp_path: Path, env: str | None, session: str | None) -> tuple[Path, Path]:
    env_file, session_file = tmp_path / ".env", tmp_path / ".env.session"
    if env is not None:
        env_file.write_text(env)
    if session is not None:
        session_file.write_text(session)
    return env_file, session_file


def test_env_files_are_at_the_repository_root() -> None:
    assert ENV_FILES == (REPO_ROOT / ".env", REPO_ROOT / ".env.session")
    assert (REPO_ROOT / "Makefile").exists()


def test_defaults_when_nothing_is_set(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    settings = Settings(_env_file=_files(tmp_path, None, None))  # type: ignore[call-arg]
    assert settings.db_name == "elip_dev"
    assert settings.api_port == 8100
    assert settings.web_port == 3100
    assert settings.db_port == 5544
    assert settings.embedding_url == "http://localhost:8544"
    assert settings.embedding_dim == 768


def test_session_file_overrides_env_file(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    files = _files(
        tmp_path,
        "DB_NAME=from_env_file\nAPI_PORT=9001\nPUBLIC_NAME=Shared\n",
        "DB_NAME=from_session\nAPI_PORT=9002\n",
    )
    settings = Settings(_env_file=files)  # type: ignore[call-arg]
    assert settings.db_name == "from_session"
    assert settings.api_port == 9002
    assert settings.public_name == "Shared"  # only in .env, so it comes through
    assert settings.web_port == 3100  # in neither, so the default


def test_environment_overrides_both_files(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    files = _files(tmp_path, "DB_NAME=from_env_file\n", "DB_NAME=from_session\nWEB_PORT=3999\n")
    clean_env.setenv("DB_NAME", "from_environment")
    settings = Settings(_env_file=files)  # type: ignore[call-arg]
    assert settings.db_name == "from_environment"
    assert settings.web_port == 3999


def test_missing_env_file_is_fine(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    files = _files(tmp_path, None, "DB_NAME=only_session\n")
    assert Settings(_env_file=files).db_name == "only_session"  # type: ignore[call-arg]


def test_tests_use_the_test_database(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    files = _files(tmp_path, None, "DB_NAME=elip_p1_s9\n")
    dev = Settings(_env_file=files, app_env="development")  # type: ignore[call-arg]
    test = Settings(_env_file=files, app_env="test")  # type: ignore[call-arg]
    assert dev.database_name == "elip_p1_s9"
    assert test.database_name == "elip_p1_s9_test"
    assert test.database_url.endswith("/elip_p1_s9_test")
    assert test.database_url.startswith("postgresql+psycopg://")
    assert test.psycopg_dsn.startswith("postgresql://")


def test_password_is_escaped_in_the_url(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    settings = Settings(_env_file=_files(tmp_path, None, None), db_password="p@ss/w:rd")  # type: ignore[call-arg]
    assert "p%40ss%2Fw%3Ard@" in settings.database_url
    assert "p@ss" not in repr(settings)


def test_allowed_origins_follow_the_web_port(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    settings = Settings(_env_file=_files(tmp_path, None, "WEB_PORT=3105\n"))  # type: ignore[call-arg]
    assert "http://localhost:3105" in settings.allowed_origins


def test_env_example_lists_every_setting() -> None:
    import re

    text = (REPO_ROOT / ".env.example").read_text()
    documented = set(re.findall(r"^#? ?([A-Z][A-Z0-9_]*)=", text, re.M))
    missing = [name.upper() for name in Settings.model_fields if name.upper() not in documented]
    assert missing == []
