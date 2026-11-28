"""The public page of a hosted job: open, paused, closed, not hosted, no
personal data, safe headers, rate limit, JobPosting JSON-LD (P3-S4)."""

from __future__ import annotations

import json

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.models import Role
from app.core.errors import NotFoundError
from app.jobs import public
from app.jobs.models import Company, Job
from tests.companies.applications.conftest import PHONE, as_, make_world

BASE = "/api/public/jobs"


async def _slug(db: AsyncSession, job_id) -> str:  # type: ignore[no-untyped-def]
    slug = await public.public_slug(db, job_id)
    await db.commit()
    return slug


async def test_open_hosted_job_page(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db)
    slug = await _slug(db, w.job_id)
    assert slug.startswith("senior-backend-engineer-")
    assert await public.public_slug(db, w.job_id) == slug  # stable

    got = await client.get(f"{BASE}/{slug}")
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["title"] == "Senior Backend Engineer"
    assert body["company"] == {
        "name": "Acme",
        "description": "We build ledgers.",
        "website": "https://acme.com",
    }
    assert body["work_mode"] == "hybrid" and body["locations"] == ["Bengaluru"]
    assert body["summary"] == "Own the ledger APIs."
    assert body["salary"] == {"min": 4000000, "max": 5500000, "currency": "INR", "period": "year"}
    assert body["url"].endswith(f"/jobs/{slug}")
    ld = body["json_ld"]
    assert ld["@type"] == "JobPosting" and ld["title"] == "Senior Backend Engineer"
    assert ld["hiringOrganization"]["name"] == "Acme"
    assert ld["employmentType"] == "FULL_TIME"
    assert ld["jobLocation"][0]["address"] == {
        "@type": "PostalAddress",
        "addressLocality": "Bengaluru",
        "addressCountry": "IN",
    }
    assert ld["baseSalary"]["value"]["minValue"] == 4000000
    assert "validThrough" not in ld and "jobLocationType" not in ld  # nothing invented
    assert got.headers["x-content-type-options"] == "nosniff"
    assert got.headers["x-frame-options"] == "DENY"
    assert "public" in got.headers["cache-control"]
    assert "set-cookie" not in got.headers


async def test_title_change_keeps_the_link(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db)
    slug = await _slug(db, w.job_id)
    await db.execute(update(Job).where(Job.id == w.job_id).values(title="Staff Engineer"))
    await db.commit()
    got = await client.get(f"{BASE}/{slug}")
    assert got.status_code == 200 and got.json()["slug"].startswith("staff-engineer-")
    token = slug.rsplit("-", 1)[1]
    assert (await client.get(f"{BASE}/{token}")).status_code == 200


async def test_no_personal_data(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db)
    slug = await _slug(db, w.job_id)
    blob = (await client.get(f"{BASE}/{slug}")).text
    for p in w.people:
        for secret in (p.email, p.contact_email, p.name, str(p.profile_id), str(p.user_id)):
            assert secret not in blob
    for secret in (w.member_email, "Meera", str(w.member_id), PHONE, str(w.org_id)):
        assert secret not in blob


@pytest.mark.parametrize("status", ["paused", "closed"])
async def test_paused_or_closed_is_gone(
    db: AsyncSession, client: httpx.AsyncClient, status: str
) -> None:
    w = await make_world(db, people=0)
    slug = await _slug(db, w.job_id)
    await db.execute(update(Role).where(Role.id == w.role_id).values(status=status))
    await db.commit()
    got = await client.get(f"{BASE}/{slug}")
    assert got.status_code == 410
    assert got.json()["error"]["code"] == "job_closed"
    assert got.json()["error"]["message"] == "This job is no longer taking applications."
    assert got.headers["x-content-type-options"] == "nosniff"


async def test_not_hosted_and_unknown_are_404(db: AsyncSession, client: httpx.AsyncClient) -> None:
    company = Company(name="Scraped Co", domain="scraped.example")
    db.add(company)
    await db.flush()
    job = Job(company_id=company.id, title="Engineer", description="x", content_hash="h1")
    db.add(job)
    await db.flush()
    with pytest.raises(NotFoundError):
        await public.public_slug(db, job.id)
    # Even with a token planted for it, a scraped job has no page.
    db.add(public.JobPublicPage(job_id=job.id, token="abcdefghij"))
    await db.commit()
    assert (await client.get(f"{BASE}/engineer-abcdefghij")).status_code == 404
    assert (await client.get(f"{BASE}/engineer-zzzzzzzzzz")).status_code == 404
    assert (await client.get(f"{BASE}/nonsense")).status_code == 404


async def test_rate_limited(
    db: AsyncSession, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = await make_world(db, people=0)
    slug = await _slug(db, w.job_id)
    monkeypatch.setattr(public, "limiter", public.RateLimiter(limit=3, window_seconds=60))
    codes = [(await client.get(f"{BASE}/{slug}")).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


async def test_remote_json_ld(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db, people=0)
    await db.execute(
        update(Job)
        .where(Job.id == w.job_id)
        .values(work_mode="remote", locations=[], salary_currency=None, employment_type=None)
    )
    slug = await _slug(db, w.job_id)
    body = (await client.get(f"{BASE}/{slug}")).json()
    ld = body["json_ld"]
    assert ld["jobLocationType"] == "TELECOMMUTE"
    assert ld["applicantLocationRequirements"] == [{"@type": "Country", "name": "IN"}]
    assert "baseSalary" not in ld and "employmentType" not in ld and "jobLocation" not in ld
    assert body["salary"] is None
    json.dumps(ld)


async def test_company_gets_the_public_page(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db, people=0)
    await db.commit()
    got = await client.get(
        f"/api/companies/roles/{w.role_id}/public-page", headers=as_(w.member_email)
    )
    assert got.status_code == 200, got.text
    page = got.json()
    assert page["path"] == f"/jobs/{page['slug']}"
    assert (await client.get(page["api_path"])).status_code == 200
