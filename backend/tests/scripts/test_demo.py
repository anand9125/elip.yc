"""L1: `make demo` builds the same world every time, calls no model, and
`make demo-reset` removes only the demo rows."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_models import User
from app.jobs.models import Company
from app.llm.models import LlmCall
from app.models import Base
from scripts import demo

_TABLES = [t.name for t in Base.metadata.sorted_tables]


async def _ids(db: AsyncSession) -> dict[str, set[Any]]:
    out = {}
    for table in _TABLES:
        out[table] = set((await db.execute(text(f'SELECT id FROM "{table}"'))).scalars().all())
    return out


async def _other_data(db: AsyncSession) -> None:
    db.add(User(id=uuid.uuid4(), email="real.person@example.org", name="Real", role="candidate"))
    db.add(Company(id=uuid.uuid4(), name="Real Co", domain="real.example.org"))
    await db.commit()


async def test_build_twice_gives_the_same_world_and_calls_no_model(db: AsyncSession) -> None:
    await demo.build(db)
    await db.commit()
    first = await _ids(db)
    await demo.build(db)
    await db.commit()
    second = await _ids(db)
    assert first == second
    counts = await demo.remaining(db)
    assert counts["users"] == 10 and counts["orgs"] == 2 and counts["roles"] == 5
    assert counts["hires"] == 2
    assert await db.scalar(select(func.count()).select_from(LlmCall)) == 0


async def test_reset_removes_only_demo_rows(db: AsyncSession) -> None:
    await _other_data(db)
    before = await _ids(db)
    await demo.build(db)
    await db.commit()
    deleted = await demo.reset(db)
    await db.commit()
    assert deleted["users"] == 10
    assert all(v == 0 for v in (await demo.remaining(db)).values())
    after = await _ids(db)
    assert after == before  # every other row is still there, nothing added


async def test_every_state_is_present(db: AsyncSession) -> None:
    await demo.build(db)
    await db.commit()

    async def states(sql: str) -> set[str]:
        return set((await db.execute(text(sql))).scalars().all())

    assert await states("SELECT status FROM introductions") >= {
        "requested",
        "accepted",
        "declined",
        "expired",
    }
    assert await states("SELECT status FROM roles") == {"open", "paused", "draft"}
    assert await states("SELECT status FROM tailored_resumes") == {"draft", "approved", "rejected"}
    assert await states("SELECT status FROM hires") == {"paid", "invoiced"}
    assert await states("SELECT status FROM matches") == {"kept", "ruled_out"}
    assert await states("SELECT access FROM organizations") == {"approved", "pending"}
    assert await states("SELECT kind FROM notifications") >= {"digest", "introduction_requested"}
    emails = await states("SELECT email FROM users")
    assert all(e.endswith("@demo.example.com") for e in emails)


async def _get(client: httpx.AsyncClient, who: str, path: str, role: str | None = None) -> Any:
    headers = {"X-Dev-User": demo.email(who)}
    if role:
        headers["X-Dev-Role"] = role
    r = await client.get(f"/api{path}", headers=headers)
    assert r.status_code == 200, (path, r.status_code, r.text[:300])
    return r.json()


async def test_the_screens_read_the_demo_world_without_a_model_call(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    await demo.build(db)
    await db.commit()
    role_id = demo.did("role", "r_backend")
    shortlist = await _get(
        client, "nw_member", f"/companies/roles/{role_id}/shortlist", "company_member"
    )
    assert len(shortlist["entries"]) >= 2
    assert all(e["explanation"] for e in shortlist["entries"])  # stored, not rewritten
    roles = await _get(client, "nw_owner", "/companies/roles", "company_member")
    assert len(roles["items"]) == 5
    await _get(client, "nw_owner", "/companies/hires", "company_member")
    profile_id = demo.did("profile", "asha")
    matches = await _get(client, "asha", f"/matching/profiles/{profile_id}/matches")
    assert matches
    await _get(client, "asha", "/delivery/notifications")
    await _get(client, "asha", "/delivery/tailored-resumes")
    await _get(client, "asha", "/introductions")
    await _get(client, "asha", "/agent/conversations")
    await _get(client, "admin", "/companies/admin/organizations", "admin")
    assert await db.scalar(select(func.count()).select_from(LlmCall)) == 0


# --- make jobs and make doctor (L1) ------------------------------------------------


def test_jobs_lists_every_periodic_task_with_a_next_run() -> None:
    from scripts import jobs

    rows = {r.periodic_id: r for r in jobs.scheduled()}
    assert {"jobs.refresh", "delivery.digest_tick"} <= set(rows)
    assert all(r.next_run is not None for r in rows.values())


async def test_running_the_job_refresh_needs_force() -> None:
    import pytest

    from scripts import jobs

    with pytest.raises(SystemExit, match="paid enrichment"):
        await jobs.run_now("jobs.refresh")


def test_doctor_says_what_is_wrong_when_the_database_is_down() -> None:
    from app.core.config import Settings
    from scripts import doctor

    down = Settings(db_port=1, app_env="test")
    results = {r.name: r for r in doctor.run(down)}
    assert results["database"].state == "FAIL" and "make infra" in results["database"].message
    assert results["migrations"].state == "FAIL"
