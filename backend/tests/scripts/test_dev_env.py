"""scripts/dev-env.sh: environment, then .env.session, then .env, then defaults (L6)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def _run(tmp: Path, files: dict[str, str], env: dict[str, str] | None = None) -> str:
    (tmp / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "dev-env.sh", tmp / "scripts" / "dev-env.sh")
    for name, text in files.items():
        (tmp / name).write_text(text)
    clean = {k: v for k, v in os.environ.items() if k not in ("DB_NAME", "API_PORT", "WEB_PORT")}
    out = subprocess.run(
        ["bash", "-c", 'source scripts/dev-env.sh && echo "$DB_NAME $API_PORT $WEB_PORT"'],
        cwd=tmp,
        env={**clean, **(env or {})},
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip()


def test_env_file_db_name_is_used(tmp_path: Path) -> None:
    assert _run(tmp_path, {".env": "LLM_PROVIDER=fake\nDB_NAME=elip_try  # mine\n"}) == (
        "elip_try 8100 3100"
    )


def test_session_file_beats_env_file_and_environment_beats_both(tmp_path: Path) -> None:
    files = {".env": "DB_NAME=a\nWEB_PORT=1\n", ".env.session": "DB_NAME=b\n"}
    assert _run(tmp_path, files, {"WEB_PORT": "2"}) == "b 8100 2"
