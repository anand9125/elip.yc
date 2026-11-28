"""Data lifecycle (L3 area 11).

Export holds everything about the person and nothing about anyone else.
Deletion leaves nothing: no row in any table, no stored file, no queued task
carries a private value or the person's ids. An anonymised hire keeps the
money facts and nothing personal.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Base
from tests.security.world import (
    B_PRIVATE_VALUES,
    PRIVATE_VALUES,
    SECRET_CHAT,
    SECRET_CONTACT_EMAIL,
    SECRET_DEALBREAKER,
    SECRET_NAME,
    SECRET_PHONE,
    as_,
    build_world,
)

TABLES = [t.name for t in Base.metadata.sorted_tables]


async def _dump(db: AsyncSession) -> dict[str, str]:
    out: dict[str, str] = {}
    for table in [*TABLES, "procrastinate_jobs"]:
        rows = (await db.execute(text(f'SELECT row_to_json(t)::text FROM "{table}" t'))).scalars()
        out[table] = "\n".join(rows.all())
    return out


def _files() -> dict[str, bytes]:
    root = Path(get_settings().file_store_dir)
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


async def test_export_is_everything_and_only_mine(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await build_world(db, client)
    r = await client.get("/api/account/export", headers=as_(w.cand_a))
    assert r.status_code == 200
    body = r.text
    for value in (SECRET_NAME, SECRET_CONTACT_EMAIL, SECRET_PHONE, SECRET_DEALBREAKER, SECRET_CHAT):
        assert value in body, value
    for name in ("intro_a", "application_a", "tailored_a", "conv_a", "match_a", "pref_a"):
        assert w.id(name) in body, name
    assert not [v for v in B_PRIVATE_VALUES if v in body]
    assert w.id("profile_b") not in body
    assert isinstance(json.loads(body), dict)
    for secret in ("token_hash", "code_hash"):
        assert secret not in body


async def test_delete_leaves_nothing(db: AsyncSession, client: httpx.AsyncClient) -> None:
    older = set(_files())  # the file store is shared by the whole test run
    w = await build_world(db, client)
    profile_a = w.id("profile_a")
    user_a = str(w.user_ids["cand_a"])
    before = await _dump(db)
    assert any(SECRET_NAME in v for v in before.values())
    files_before = _files()
    assert any(b"ZQ-RESUME-BYTES" in data for data in files_before.values())

    r = await client.post("/api/account/delete", json={"confirm": w.cand_a}, headers=as_(w.cand_a))
    assert r.status_code < 300, r.text
    db.expire_all()

    after = await _dump(db)
    problems = []
    for table, dump in after.items():
        leaked = [v for v in PRIVATE_VALUES if v.lower() in dump.lower()]
        if leaked:
            problems.append(f"{table}: {leaked}")
        for kind, value in (("profile id", profile_a), ("user id", user_a)):
            if value in dump and table != "audit_log":
                problems.append(f"{table}: {kind}")
    assert not problems, problems
    # The audit log keeps that a deletion happened, with no personal data.
    assert SECRET_NAME not in after["audit_log"] and w.cand_a not in after["audit_log"]

    files_after = _files()
    left = [
        k
        for k, data in files_after.items()
        if k not in older and (b"ZQ-" in data or profile_a in k)
    ]
    assert not left, left
    # Candidate B's things are untouched.
    assert any(B_PRIVATE_VALUES[0] in v for v in after.values())

    # The hire that came from A's introduction stays for billing, anonymised.
    hire = await db.execute(
        text("SELECT row_to_json(h)::text FROM hires h WHERE id = :id"),
        {"id": uuid.UUID(w.id("hire_a"))},
    )
    row = hire.scalar()
    if row is not None:
        data = json.loads(row)
        assert data["anonymised_at"] is not None
        assert data["base_salary"] > 0 and data["fee_amount"] > 0
        assert not [v for v in PRIVATE_VALUES if v in row]

    # Signed in again with the old email, the person starts from nothing.
    r = await client.get("/api/people/profile", headers=as_(w.cand_a))
    assert r.status_code == 404
