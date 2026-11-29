"""P3-S8: the admin console's read-only views."""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs.models import Company, JobSource

ADMIN = {"X-Dev-User": "admin@elip.example.com", "X-Dev-Role": "admin"}


async def test_spend_and_ingestion_are_for_admins_only(client: httpx.AsyncClient) -> None:
    for path in ("/api/admin/spend", "/api/admin/ingestion"):
        assert (await client.get(path)).status_code == 401
        user = await client.get(path, headers={"X-Dev-User": "someone@mail.test"})
        assert user.status_code == 403, path


async def test_spend_reads_the_ledger(client: httpx.AsyncClient) -> None:
    got = await client.get("/api/admin/spend", headers=ADMIN)
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["limit_usd"] > 0
    assert abs(body["total_usd"] - sum(r["cost_usd"] for r in body["rows"])) < 1e-6
    assert body["left_usd"] == max(body["limit_usd"] - body["total_usd"], 0)


async def test_ingestion_health_counts_sources(db: AsyncSession, client: httpx.AsyncClient) -> None:
    company = Company(name="Acme", domain="acme.com")
    db.add(company)
    await db.flush()
    db.add_all(
        [
            JobSource(company_id=company.id, kind="greenhouse", board_token=uuid.uuid4().hex),
            JobSource(
                company_id=company.id,
                kind="lever",
                board_token="acme",
                status="failing",
                last_error="404 from the board",
            ),
        ]
    )
    await db.commit()
    got = await client.get("/api/admin/ingestion", headers=ADMIN)
    assert got.status_code == 200, got.text
    body = got.json()
    kinds = {(s["kind"], s["status"]): s["count"] for s in body["sources"]}
    assert kinds == {("greenhouse", "active"): 1, ("lever", "failing"): 1}
    assert body["failing"][0]["last_error"] == "404 from the board"
