"""Create, migrate and drop databases. Used by ``make db`` and by the test setup.

python -m app.core.db_admin migrate     create the database if missing, upgrade to head
python -m app.core.db_admin downgrade   downgrade to base
python -m app.core.db_admin current     print the current revision
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import psycopg
from alembic.config import Config
from psycopg import sql

from alembic import command
from app.core.config import BACKEND_ROOT, Settings, get_settings

_SAFE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
MAINTENANCE_DB = "postgres"


def _check_name(name: str) -> str:
    if not _SAFE_NAME.match(name):
        raise ValueError(f"unsafe database name: {name!r}")
    return name


def _admin_dsn(settings: Settings) -> str:
    return settings._dsn("postgresql", MAINTENANCE_DB)


def database_exists(name: str, settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    with psycopg.connect(_admin_dsn(settings), autocommit=True) as conn:
        row = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
    return row is not None


def ensure_database(name: str, settings: Settings | None = None) -> bool:
    """Create the database when it does not exist. Returns True when it was created."""
    settings = settings or get_settings()
    _check_name(name)
    with psycopg.connect(_admin_dsn(settings), autocommit=True) as conn:
        row = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if row is not None:
            return False
        try:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        except psycopg.errors.DuplicateDatabase:
            return False  # another session created it between the check and now
    return True


def drop_database(name: str, settings: Settings | None = None) -> None:
    """Drop a database. Refuses anything that is not a test database."""
    settings = settings or get_settings()
    _check_name(name)
    if "_test" not in name:
        raise ValueError(f"refusing to drop {name!r}: only test databases may be dropped")
    with psycopg.connect(_admin_dsn(settings), autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        )


def alembic_config(database: str | None = None, settings: Settings | None = None) -> Config:
    settings = settings or get_settings()
    cfg = Config(str(Path(BACKEND_ROOT) / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(BACKEND_ROOT) / "alembic"))
    url = settings.database_url_for(database or settings.database_name)
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    cfg.attributes["configure_logging"] = False
    return cfg


def upgrade(database: str | None = None, revision: str = "head") -> None:
    command.upgrade(alembic_config(database), revision)


def downgrade(database: str | None = None, revision: str = "base") -> None:
    command.downgrade(alembic_config(database), revision)


def migrate(database: str | None = None) -> bool:
    """Create the database if missing, then upgrade it to head."""
    name = database or get_settings().database_name
    created = ensure_database(name)
    upgrade(name)
    return created


def main(argv: list[str]) -> int:
    action = argv[1] if len(argv) > 1 else "migrate"
    name = get_settings().database_name
    if action == "migrate":
        created = migrate(name)
        print(f"database {name}: {'created' if created else 'already there'}, migrated to head")
    elif action == "downgrade":
        downgrade(name)
        print(f"database {name}: downgraded to base")
    elif action == "current":
        command.current(alembic_config(name), verbose=False)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
