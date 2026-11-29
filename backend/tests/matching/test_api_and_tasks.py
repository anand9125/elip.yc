"""Starting a run over HTTP, the queue task that does it, progress and the match list."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_models import User
from app.core.db import get_sessionmaker
from app.core.worker import run_worker
from tests.matching.conftest import profile_id_for

pytestmark = pytest.mark.usefixtures("sources", "judge_keeps_all")

ASHA = "asha.rao@example.com"


async def _drain() -> None:
    for _ in range(10):
        await run_worker(wait=False)
        async with get_sessionmaker()() as session:
            waiting = await session.scalar(
                text("SELECT count(*) FROM procrastinate_jobs WHERE status IN ('todo', 'doing')")
            )
        if not waiting:
            return
    raise AssertionError("the queue did not drain")


async def test_start_a_run_read_progress_and_list_matches(
    seeded: AsyncSession, client: httpx.AsyncClient
) -> None:
    pid = await profile_id_for(seeded, ASHA)
    await seeded.commit()
    headers = {"X-Dev-User": ASHA}

    started = await client.post(f"/api/matching/profiles/{pid}/runs", headers=headers)
    assert started.status_code == 202, started.text
    body = started.json()
    assert body["state"] == "running" and body["stage"] == "queued"
    run_id = body["run_id"]

    await _drain()

    progress = await client.get(f"/api/matching/runs/{run_id}", headers=headers)
    assert progress.status_code == 200
    done = progress.json()
    assert done["state"] == "done" and done["stage"] == "done"
    assert done["counts"]["judged"] == done["counts"]["reranked"] > 0 and done["counts"]["kept"] > 0
    assert done["duration_ms"] > 0

    listed = await client.get(
        f"/api/matching/profiles/{pid}/matches", params={"limit": 5}, headers=headers
    )
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert len(items) == 5 and items[0]["status"] == "kept"
    ruled = await client.get(
        f"/api/matching/profiles/{pid}/matches",
        params={"status": "ruled_out", "limit": 200},
        headers=headers,
    )
    assert ruled.json()["items"] and all(m["status"] == "ruled_out" for m in ruled.json()["items"])

    # A second run through the queue is skipped.
    again = await client.post(f"/api/matching/profiles/{pid}/runs", headers=headers)
    await _drain()
    second = await client.get(f"/api/matching/runs/{again.json()['run_id']}", headers=headers)
    assert second.json()["state"] == "skipped"
    assert second.json()["counts"]["judged"] == 0


async def test_only_the_owner_or_an_admin_may_see_a_profile(
    seeded: AsyncSession, client: httpx.AsyncClient
) -> None:
    pid = await profile_id_for(seeded, ASHA)
    await seeded.commit()
    other = {"X-Dev-User": "wei.tan@example.com"}
    assert (
        await client.post(f"/api/matching/profiles/{pid}/runs", headers=other)
    ).status_code == 404  # L3: not yours is 404
    assert (
        await client.get(f"/api/matching/profiles/{pid}/matches", headers=other)
    ).status_code == 404  # L3: not yours is 404
    assert (await client.get(f"/api/matching/profiles/{pid}/matches")).status_code == 401
    admin = {"X-Dev-User": "ops@example.com", "X-Dev-Role": "admin"}
    assert (
        await client.get(f"/api/matching/profiles/{pid}/matches", headers=admin)
    ).status_code == 200


async def test_job_runs_are_for_admins(seeded: AsyncSession, client: httpx.AsyncClient) -> None:
    from app.jobs.models import Job

    job_id = await seeded.scalar(select(Job.id).limit(1))
    await seeded.commit()
    asha = {"X-Dev-User": ASHA}
    assert (await client.post(f"/api/matching/jobs/{job_id}/runs", headers=asha)).status_code == 403
    admin_email = "ops@example.com"
    admin = {"X-Dev-User": admin_email, "X-Dev-Role": "admin"}
    started = await client.post(f"/api/matching/jobs/{job_id}/runs", headers=admin)
    assert started.status_code == 202, started.text
    await _drain()
    # The dev header created the user with the admin role.
    role = await seeded.scalar(select(User.role).where(User.email == admin_email))
    assert role == "admin"
    done = await client.get(f"/api/matching/runs/{started.json()['run_id']}", headers=admin)
    assert done.json()["state"] == "done" and done.json()["counts"]["retrieved"] == 12
    assert (
        await client.get(f"/api/matching/runs/{started.json()['run_id']}", headers=asha)
    ).status_code == 404  # L3: not yours is 404


async def test_match_cards_feedback_and_latest_run(
    seeded: AsyncSession, client: httpx.AsyncClient
) -> None:
    pid = await profile_id_for(seeded, ASHA)
    await seeded.commit()
    headers = {"X-Dev-User": ASHA}
    assert (
        await client.get(f"/api/matching/profiles/{pid}/runs/latest", headers=headers)
    ).status_code == 404

    started = await client.post(f"/api/matching/profiles/{pid}/runs", headers=headers)
    await _drain()
    latest = await client.get(f"/api/matching/profiles/{pid}/runs/latest", headers=headers)
    assert latest.json()["run_id"] == started.json()["run_id"]
    assert latest.json()["state"] == "done"

    items = (await client.get(f"/api/matching/profiles/{pid}/matches", headers=headers)).json()[
        "items"
    ]
    first = items[0]
    assert first["job"]["title"] and first["job"]["company_name"]
    assert first["feedback"] is None
    ruled = (
        await client.get(
            f"/api/matching/profiles/{pid}/matches",
            params={"status": "ruled_out", "limit": 200},
            headers=headers,
        )
    ).json()["items"]
    with_rule = [m for m in ruled if m["ruled_out_by"]]
    assert with_rule and all(m["rule"]["statement"] for m in with_rule)

    saved = await client.post(
        f"/api/matching/matches/{first['id']}/feedback", json={"action": "saved"}, headers=headers
    )
    assert saved.status_code == 201, saved.text
    await client.post(
        f"/api/matching/matches/{first['id']}/feedback",
        json={"action": "not_for_me", "reason": "too far"},
        headers=headers,
    )
    again = (await client.get(f"/api/matching/profiles/{pid}/matches", headers=headers)).json()[
        "items"
    ]
    assert next(m for m in again if m["id"] == first["id"])["feedback"] == "not_for_me"

    other = {"X-Dev-User": "wei.tan@example.com"}
    assert (
        await client.post(
            f"/api/matching/matches/{first['id']}/feedback", json={"action": "saved"}, headers=other
        )
    ).status_code == 404  # L3: not yours is 404


async def test_tracker_stages_and_hand_added_applications(
    seeded: AsyncSession, client: httpx.AsyncClient
) -> None:
    pid = await profile_id_for(seeded, ASHA)
    await seeded.commit()
    headers = {"X-Dev-User": ASHA}
    await client.post(f"/api/matching/profiles/{pid}/runs", headers=headers)
    await _drain()
    matches = (await client.get(f"/api/matching/profiles/{pid}/matches", headers=headers)).json()
    first = matches["items"][0]
    assert first["feedback_at"] is None

    # A match moves along the board: the newest stage is the one shown, with its time.
    for stage in ("saved", "ready", "interview", "offer", "closed"):
        moved = await client.post(
            f"/api/matching/matches/{first['id']}/feedback", json={"action": stage}, headers=headers
        )
        assert moved.status_code == 201
    again = (await client.get(f"/api/matching/profiles/{pid}/matches", headers=headers)).json()
    shown = next(m for m in again["items"] if m["id"] == first["id"])
    assert shown["feedback"] == "closed"
    assert shown["feedback_at"] is not None

    # A job the person found themselves: add it, move it, and only they can see or change it.
    added = await client.post(
        "/api/matching/tracked",
        json={"company": " Pixelcraft ", "role": "Designer", "url": "https://example.com/job"},
        headers=headers,
    )
    assert added.status_code == 201
    row = added.json()
    assert (row["company"], row["stage"]) == ("Pixelcraft", "applied")
    assert (
        await client.post(
            "/api/matching/tracked",
            json={"company": "X", "role": "Y", "url": "javascript:alert(1)"},
            headers=headers,
        )
    ).status_code == 422
    moved = await client.patch(
        f"/api/matching/tracked/{row['id']}", json={"stage": "interview"}, headers=headers
    )
    assert moved.json()["stage"] == "interview"

    other = {"X-Dev-User": "wei.tan@example.com"}
    assert (await client.get("/api/matching/tracked", headers=other)).json() == []
    assert (
        await client.patch(
            f"/api/matching/tracked/{row['id']}", json={"stage": "offer"}, headers=other
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/matching/tracked/{row['id']}", headers=other)
    ).status_code == 404
    assert len((await client.get("/api/matching/tracked", headers=headers)).json()) == 1
    assert (
        await client.delete(f"/api/matching/tracked/{row['id']}", headers=headers)
    ).status_code == 204
    assert (await client.get("/api/matching/tracked", headers=headers)).json() == []
