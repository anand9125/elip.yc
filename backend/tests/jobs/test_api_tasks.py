"""Read endpoints and the scheduled refresh task."""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.queue import queue_app
from app.jobs import tasks
from app.jobs.ingest import RefreshOptions, refresh_source
from tests.jobs.helpers import MockConnector, make_source, posting, use_fake_enrichment


async def _seed(db: AsyncSession) -> None:
    use_fake_enrichment()
    source = await make_source(db)
    board = MockConnector(
        [
            posting("1"),
            posting("2", "Data Analyst", description="SQL dashboards. Remote within Germany."),
        ]
    )
    await refresh_source(source.id, options=RefreshOptions(), connector=board)


async def test_search_endpoint(client: httpx.AsyncClient, db: AsyncSession) -> None:
    await _seed(db)
    client.headers["X-Dev-User"] = "searcher@mail.test"  # L3: signed in only
    response = await client.post(
        "/api/jobs/search",
        json={"query": "payment APIs", "filters": {"work_modes": ["remote"]}, "limit": 5},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 2
    assert body["hits"][0]["job"]["title"] == "Backend Engineer"
    assert body["hits"][0]["text_score"] is not None

    response = await client.get("/api/jobs/search", params={"q": "dashboards"})
    assert response.json()["hits"][0]["job"]["title"] == "Data Analyst"

    bad = await client.post("/api/jobs/search", json={"filters": {"work_modes": ["moon"]}})
    assert bad.status_code == 422


async def test_job_detail_endpoint(client: httpx.AsyncClient, db: AsyncSession) -> None:
    await _seed(db)
    client.headers["X-Dev-User"] = "searcher@mail.test"  # L3: signed in only
    hits = (await client.get("/api/jobs/search")).json()["hits"]
    job_id = hits[0]["job"]["id"]
    response = await client.get(f"/api/jobs/{job_id}")
    assert response.status_code == 200
    assert response.json()["id"] == job_id
    missing = await client.get(f"/api/jobs/{uuid.uuid4()}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


async def test_scheduled_refresh_enqueues_one_task_per_board(db: AsyncSession, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr("app.jobs.tasks.boards.load_boards", lambda: [])
    await make_source(db, "A", "a")
    await make_source(db, "B", "b")
    paused = await make_source(db, "C", "c")
    paused.status = "paused"
    await db.commit()
    assert await tasks.enqueue_all_refreshes() == 2
    assert await tasks.enqueue_all_refreshes() == 0  # already waiting: not queued twice
    rows = (await db.execute(text("SELECT task_name FROM procrastinate_jobs"))).scalars().all()
    assert rows == ["jobs.refresh_source", "jobs.refresh_source"]


def test_tasks_are_registered_and_periodic() -> None:
    names = set(queue_app.tasks)
    assert {"jobs.scheduled_refresh", "jobs.refresh_source", "jobs.embed_backfill"} <= names
    periodic = list(queue_app.periodic_registry.periodic_tasks.values())
    assert any(p.task.name == "jobs.scheduled_refresh" for p in periodic)


async def test_refresh_source_task_runs_a_board(db: AsyncSession, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    use_fake_enrichment()
    source = await make_source(db)
    monkeypatch.setattr(
        "app.jobs.ingest.connector_for", lambda kind, client=None: MockConnector([posting("1")])
    )
    result = await tasks.refresh_source(str(source.id))
    assert result["new"] == 1
