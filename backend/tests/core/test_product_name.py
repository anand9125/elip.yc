"""The public product name (B48): one config value, Kith by default."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import Settings


@pytest.fixture
def no_name(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in ("PRODUCT_NAME", "PUBLIC_NAME"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_default_is_kith(no_name: pytest.MonkeyPatch, tmp_path: Path) -> None:
    settings = Settings(_env_file=(tmp_path / "none",))  # type: ignore[call-arg]
    assert settings.public_name == "Kith"


def test_product_name_wins(no_name: pytest.MonkeyPatch, tmp_path: Path) -> None:
    no_name.setenv("PRODUCT_NAME", "Other")
    settings = Settings(_env_file=(tmp_path / "none",))  # type: ignore[call-arg]
    assert settings.public_name == "Other"


def test_older_public_name_still_read(no_name: pytest.MonkeyPatch, tmp_path: Path) -> None:
    no_name.setenv("PUBLIC_NAME", "Older")
    settings = Settings(_env_file=(tmp_path / "none",))  # type: ignore[call-arg]
    assert settings.public_name == "Older"
