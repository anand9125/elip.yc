"""Fixtures for roles and shortlists: seeded people, an approved organization with a
member, a fake intake reply and a judge that keeps everyone."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.companies.models import Organization, OrgMember
from app.companies.roles import intake
from app.core.auth_models import User
from app.core.db import get_sessionmaker
from app.core.worker import run_worker
from app.matching.judge import PURPOSE as JUDGE_PURPOSE
from tests.matching.conftest import fake_judge

BACKEND_ROLE = """Senior Backend Engineer, Payments (Bengaluru, hybrid).
You will own our settlement ledger and payment routing services in Python and Go
on PostgreSQL and Kafka. 6+ years building distributed systems.
Pay: INR 45,00,000 - 60,00,000 per year base. Hybrid: 3 days a week in our Bengaluru office."""

INTAKE_REPLY: dict[str, Any] = {
    "title": "Senior Backend Engineer, Payments",
    "seniority": "senior",
    "work_mode": "hybrid",
    "employment_type": None,
    "locations": ["Bengaluru, India"],
    "country_codes": ["IN"],
    "salary_min": 4500000,
    "salary_max": 6000000,
    "salary_currency": "INR",
    "salary_quote": "INR 45,00,000 - 60,00,000 per year base",
    "role_type": "engineering",
    "industry": None,
    "skills": ["Python", "Go", "PostgreSQL", "Kafka"],
    "summary": "Own the settlement ledger and payment routing services.",
}


@dataclass
class Org:
    id: uuid.UUID
    email: str  # a member's email (X-Dev-User)

    @property
    def headers(self) -> dict[str, str]:
        return {"X-Dev-User": self.email}


async def make_org(
    session: AsyncSession, name: str, domain: str, email: str, access: str = "approved"
) -> Org:
    user = User(email=email, name=email.split("@")[0], role="company_member")
    org = Organization(name=name, domain=domain, access=access)
    session.add_all([user, org])
    await session.flush()
    session.add(OrgMember(organization_id=org.id, user_id=user.id, role="owner"))
    await session.commit()
    return Org(org.id, email)


@pytest.fixture
async def seeded(db: AsyncSession) -> AsyncSession:
    from scripts.seed import seed

    await seed()
    return db


@pytest.fixture
async def org(seeded: AsyncSession) -> Org:
    return await make_org(seeded, "Juniper Pay", "juniperpay.example", "hr@juniperpay.example")


@pytest.fixture(autouse=True)
def fake_replies() -> None:
    llm.fake_llm.on_structured(intake.PURPOSE, INTAKE_REPLY)
    llm.fake_llm.on_structured(JUDGE_PURPOSE, fake_judge)


async def drain() -> None:
    for _ in range(10):
        await run_worker(wait=False)
        async with get_sessionmaker()() as session:
            waiting = await session.scalar(
                text("SELECT count(*) FROM procrastinate_jobs WHERE status IN ('todo', 'doing')")
            )
        if not waiting:
            return
    raise AssertionError("the queue did not drain")
