"""B50: any approved member may report a hire; refunds and prior-contact claims are
for owners. A plain member is answered 403 ``owner_only`` (their own organization,
so nothing is revealed); another organization still gets 404."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.hires.models import HireRefundRequest, PriorContactClaim
from app.companies.models import Hire
from tests.security.world import as_, build_world


async def test_a_plain_member_may_preview_and_report_a_hire(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await build_world(db, client)
    # A fresh accepted introduction (B's), with no hire yet.
    r = await client.post(
        "/api/companies/introductions",
        json={"role_id": w.id("role"), "profile_id": w.id("profile_b")},
        headers=as_(w.owner_a),
    )
    intro_b = r.json()["id"]
    r = await client.post(f"/api/introductions/{intro_b}/accept", headers=as_(w.cand_b))
    assert r.status_code == 200, r.text
    today = str(datetime.now(UTC).date())
    body = {
        "introduction_id": intro_b,
        "offer_signed_date": today,
        "start_date": today,
        "base_salary": 3_000_000,
        "currency": "INR",
    }
    before = await db.scalar(select(func.count()).select_from(Hire))
    r = await client.post("/api/companies/hires/preview", json=body, headers=as_(w.member_a))
    assert r.status_code == 200, r.text
    assert await db.scalar(select(func.count()).select_from(Hire)) == before
    r = await client.post("/api/companies/hires", json=body, headers=as_(w.member_a))
    assert r.status_code == 201, r.text


async def test_refunds_and_claims_are_owner_only(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await build_world(db, client)
    refunds = await db.scalar(select(func.count()).select_from(HireRefundRequest))
    claims = await db.scalar(select(func.count()).select_from(PriorContactClaim))
    r = await client.post(
        f"/api/companies/hires/{w.id('hire_a')}/refunds",
        json={"reason": "resigned", "left_on": str(datetime.now(UTC).date())},
        headers=as_(w.member_a),
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "owner_only"
    r = await client.post(
        "/api/companies/hires/claims",
        data={"introduction_id": w.id("intro_a"), "kind": "applied", "contact_on": "2025-01-01"},
        headers=as_(w.member_a),
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "owner_only"
    # Another organization's owner still sees nothing of A's hire.
    r = await client.post(
        f"/api/companies/hires/{w.id('hire_a')}/refunds",
        json={"reason": "resigned", "left_on": str(datetime.now(UTC).date())},
        headers=as_(w.owner_b),
    )
    assert r.status_code == 404
    db.expire_all()
    assert await db.scalar(select(func.count()).select_from(HireRefundRequest)) == refunds
    assert await db.scalar(select(func.count()).select_from(PriorContactClaim)) == claims
