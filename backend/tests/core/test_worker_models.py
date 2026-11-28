"""The API and worker processes load every table's mapper.

Without it, writing a profile in a task, or a preference over HTTP, failed with
``NoReferencedTableError`` (tests import ``app.models`` themselves, so only a
fresh process shows it)."""

from __future__ import annotations

import subprocess
import sys

import pytest


@pytest.mark.parametrize("entry", ["app.core.worker", "app.main"])
def test_process_entry_resolves_every_foreign_key(entry: str) -> None:
    code = (
        f"import {entry}\n"
        "from sqlalchemy.orm import configure_mappers\n"
        "from app.core.db import Base\n"
        "configure_mappers()\n"
        "[t for t in Base.metadata.sorted_tables]\n"
        "from app.people.models import Profile\n"
        "Profile.__table__.foreign_keys and [fk.column for fk in Profile.__table__.foreign_keys]\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
