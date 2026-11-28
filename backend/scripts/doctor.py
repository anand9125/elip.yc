"""`make doctor`: check the local setup and say what is wrong in plain words.

Each check prints one line: ``ok``, ``warn`` (works, but read this) or
``FAIL`` (fix this first), with what to do. Exit code 1 when anything failed.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import socket
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import psycopg

from app.core.config import REPO_ROOT, Settings, get_settings
from app.core.email import mail_catcher_ports


@dataclass
class Result:
    state: str  # ok, warn, FAIL
    name: str
    message: str


def _port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def check_docker(_: Settings) -> Result:
    if shutil.which("docker") is None:
        return Result(
            "FAIL", "docker", "Docker is not installed. Install Docker, then `make infra`."
        )
    probe = subprocess.run(
        [str(REPO_ROOT / "scripts" / "compose.sh"), "ps", "--format", "{{.Service}} {{.State}}"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if probe.returncode != 0:
        return Result(
            "FAIL", "docker", "No Docker daemon answers. Start Docker, then `make infra`."
        )
    running = [ln for ln in probe.stdout.splitlines() if ln.endswith("running")]
    names = ", ".join(ln.split()[0] for ln in running) or "nothing"
    host = os.environ.get("DOCKER_HOST")
    if host and not _docker_answers():
        return Result(
            "warn",
            "docker",
            f"DOCKER_HOST={host} points at a Docker that does not answer. The make targets "
            f"ignore it and use the Docker that is running (running: {names}), but plain "
            "`docker` commands in this shell will fail: run `unset DOCKER_HOST`, or remove it "
            "from your shell profile.",
        )
    return Result("ok", "docker", f"Docker is up; running: {names}.")


def _docker_answers() -> bool:
    probe = subprocess.run(
        ["docker", "info"], capture_output=True, text=True, timeout=20, check=False
    )
    return probe.returncode == 0


def check_database(s: Settings) -> Result:
    try:
        with psycopg.connect(s._dsn("postgresql", "postgres"), connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except psycopg.OperationalError:
        return Result(
            "FAIL",
            "database",
            f"Postgres does not answer on {s.db_host}:{s.db_port}. Start it with `make infra`.",
        )
    from app.core.db_admin import database_exists

    if not database_exists(s.database_name, s):
        return Result(
            "FAIL",
            "database",
            f"Postgres is up but the database {s.database_name} does not exist. Run `make db`.",
        )
    return Result("ok", "database", f"Postgres is up; database {s.database_name} exists.")


def check_migrations(s: Settings) -> Result:
    from alembic.script import ScriptDirectory

    from app.core.db_admin import alembic_config

    heads = set(ScriptDirectory.from_config(alembic_config(s.database_name, s)).get_heads())
    try:
        with psycopg.connect(s.psycopg_dsn, connect_timeout=3) as conn:
            rows = conn.execute("SELECT version_num FROM alembic_version").fetchall()
    except psycopg.OperationalError:
        return Result("FAIL", "migrations", "Cannot check: the database is not reachable.")
    except psycopg.errors.UndefinedTable:
        return Result("FAIL", "migrations", "The database has no tables yet. Run `make db`.")
    current = {r[0] for r in rows}
    if current == heads:
        return Result("ok", "migrations", "The database is at the latest migration.")
    return Result(
        "FAIL", "migrations", "The database is behind the code's migrations. Run `make db`."
    )


def check_llm(s: Settings) -> Result:
    has_key = s.openai_api_key is not None and bool(s.openai_api_key.get_secret_value())
    if s.llm_provider == "fake":
        return Result("ok", "openai key", "LLM_PROVIDER=fake: no key needed, nothing costs money.")
    if has_key:
        return Result(
            "warn",
            "openai key",
            "An OpenAI key is set and LLM_PROVIDER=openai: chat, matching and resume parsing "
            "make real, paid calls (`make demo` never does).",
        )
    return Result(
        "warn",
        "openai key",
        "No OpenAI key. Set LLM_PROVIDER=fake (and EMBEDDING_PROVIDER=fake) to use the app "
        "without one, or put OPENAI_API_KEY in .env.",
    )


def check_ports(s: Settings) -> Result:
    busy = [f"{name} {port}" for name, port in (("api", s.api_port), ("web", s.web_port))]
    taken = [b for b in busy if _port_open(int(b.split()[1]))]
    if not taken:
        return Result("ok", "ports", f"API port {s.api_port} and web port {s.web_port} are free.")
    return Result(
        "warn",
        "ports",
        f"In use: {', '.join(taken)}. Fine if `make dev` is already running; otherwise stop "
        "what holds them or change API_PORT / WEB_PORT in .env.session.",
    )


def check_mail(_: Settings) -> Result:
    smtp, web = mail_catcher_ports()
    try:
        with urllib.request.urlopen(f"http://localhost:{web}/api/v1/info", timeout=2):
            pass
    except OSError:
        return Result(
            "warn",
            "mail inbox",
            "The mail catcher is not running, so emails go to the log. Start it with `make infra`.",
        )
    if not _port_open(smtp):
        return Result("warn", "mail inbox", f"The inbox is up but SMTP port {smtp} is closed.")
    return Result("ok", "mail inbox", f"Inbox at http://localhost:{web} (`make mail`).")


def check_budget(s: Settings) -> Result:
    from app.llm import budget

    try:
        spent = asyncio.run(budget.total())
    except Exception as exc:  # unreachable ledger
        return Result("FAIL", "budget", f"Cannot read the spend ledger ({type(exc).__name__}).")
    cap = Decimal(str(s.llm_hard_budget_usd))
    left = cap - spent
    state = "ok" if left > 5 else ("warn" if left > 0 else "FAIL")
    return Result(
        state,
        "budget",
        f"OpenAI spend ${spent:.2f} of the ${cap:.2f} guard; ${left:.2f} left (`make budget`).",
    )


def check_env_file(_: Settings) -> Result:
    if (Path(REPO_ROOT) / ".env.session").exists() or (Path(REPO_ROOT) / ".env").exists():
        return Result("ok", "config", "Config found (.env / .env.session).")
    return Result("warn", "config", "No .env: the defaults are used (see .env.example).")


CHECKS: list[Callable[[Settings], Result]] = [
    check_docker,
    check_database,
    check_migrations,
    check_llm,
    check_ports,
    check_mail,
    check_budget,
    check_env_file,
]


def run(settings: Settings | None = None) -> list[Result]:
    s = settings or get_settings()
    out: list[Result] = []
    db_down = False
    for check in CHECKS:
        if db_down and check in (check_migrations, check_budget):
            out.append(Result("FAIL", check.__name__[6:], "Skipped: the database is down."))
            continue
        try:
            result = check(s)
        except Exception as exc:
            result = Result("FAIL", check.__name__[6:], f"Check crashed: {type(exc).__name__}")
        if check is check_database and "does not answer" in result.message:
            db_down = True
        out.append(result)
    return out


def main() -> int:
    results = run()
    for r in results:
        print(f"  {r.state:<4}  {r.name:<11} {r.message}")
    failed = [r for r in results if r.state == "FAIL"]
    print()
    print("All good." if not failed else f"{len(failed)} problem(s) to fix, listed above.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
