"""The public product name (B48): one config value, Kith by default, and no
user-facing string names the reference product ("Elip").

The codename survives in identifiers, database names, paths and comments; it
must not reach a person. Python is checked string token by string token (so
comments and names are fine), prompts and web source line by line outside
comments. Older prompt versions are kept unchanged for eval history and are
not served.
"""

from __future__ import annotations

import io
import re
import tokenize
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


ROOT = Path(__file__).resolve().parents[3]
APP = ROOT / "backend" / "app"
WEB = ROOT / "web" / "src"
WORD = re.compile(r"\bElip\b|\bELIP\b|\belip-yc\b(?![._-]?(local|jobs|development))")
# Superseded prompt versions: never loaded by the product (newest version wins).
OLD_PROMPTS = {
    "candidate.v1.md",
    "candidate.v2.md",
    "company.v1.md",
    "company.v2.md",
    "company.v3.md",
}


def _python_strings(path: Path) -> list[str]:
    found = []
    for tok in tokenize.generate_tokens(io.StringIO(path.read_text()).readline):
        if tok.type == tokenize.STRING and WORD.search(tok.string):
            found.append(f"{path.relative_to(ROOT)}:{tok.start[0]}: {tok.string[:80]}")
    return found


def offenders() -> list[str]:
    out: list[str] = []
    for path in APP.rglob("*.py"):
        out += _python_strings(path)
    for path in APP.rglob("*.md"):
        if path.name in OLD_PROMPTS or "evals" in path.parts:
            continue
        out += [
            f"{path.relative_to(ROOT)}:{n}"
            for n, line in enumerate(path.read_text().splitlines(), 1)
            if WORD.search(line)
        ]
    for path in [*WEB.rglob("*.ts"), *WEB.rglob("*.tsx")]:
        if path.name == "schema.d.ts" or ".test." in path.name:
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            code = line.split("//", 1)[0]
            if code.lstrip().startswith(("*", "/*")):
                continue
            if WORD.search(code):
                out.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()[:80]}")
    return out


def test_no_user_facing_string_names_the_reference_product() -> None:
    assert offenders() == []


def test_the_check_catches_one() -> None:
    assert WORD.search('"From: Elip"') and WORD.search("You are Elip,")
    assert not WORD.search("elip_dev") and not WORD.search("hello@elip-yc.local")
