"""The two reads other modules use from `companies.service`."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies import service as companies
from app.companies.models import Organization
from app.jobs.models import Company


async def test_organization_domain_and_company_link(db: AsyncSession) -> None:
    company = Company(name="Acme", domain="acme.com")
    db.add(company)
    await db.flush()
    org = Organization(name="Acme", domain="Acme.com", company_id=company.id)
    db.add(org)
    await db.flush()

    assert await companies.get_organization_domain(db, org.id) == "acme.com"
    assert await companies.get_organization_domain(db, uuid.uuid4()) is None
    assert await companies.organization_for_company(db, company.id) == org.id
    assert await companies.organization_for_company(db, uuid.uuid4()) is None
    expr = companies.organization_domain_expr(org.id)
    assert await db.scalar(select(expr)) == "acme.com"
    assert await db.scalar(select(companies.organization_exists_expr(org.id))) is True
    assert await db.scalar(select(companies.organization_exists_expr(uuid.uuid4()))) is False
