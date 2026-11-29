"""An approved organization with a role and a shortlist of real-looking people."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.intros.config import get_intro_settings
from app.companies.models import Organization, OrgMember, Role, Shortlist
from app.contracts import MatchStatus
from app.core.auth_models import User
from app.core.email import ConsoleEmailSender
from app.jobs.models import Company, Job
from app.matching.models import Match
from app.people.models import Profile

PHONE = "+91 98450 12345"


@dataclass
class Person:
    user_id: uuid.UUID
    profile_id: uuid.UUID
    email: str
    contact_email: str
    match_id: uuid.UUID


@dataclass
class World:
    org_id: uuid.UUID
    member_email: str
    role_id: uuid.UUID
    job_id: uuid.UUID
    people: list[Person] = field(default_factory=list)


def as_(email: str) -> dict[str, str]:
    return {"X-Dev-User": email}


async def make_org(
    db: AsyncSession, name: str, domain: str, member_email: str, access: str = "approved"
) -> tuple[uuid.UUID, uuid.UUID]:
    org = Organization(name=name, domain=domain, access=access)
    member = User(email=member_email, name="Meera Kapoor", role="company_member")
    db.add_all([org, member])
    await db.flush()
    db.add(OrgMember(organization_id=org.id, user_id=member.id, role="owner"))
    await db.flush()
    return org.id, member.id


async def make_person(db: AsyncSession, n: int, job_id: uuid.UUID, tag: str = "") -> Person:
    email = f"person{n}{tag}@mail.test"
    user = User(email=email, name=f"Person {n}")
    db.add(user)
    await db.flush()
    profile = Profile(
        user_id=user.id,
        full_name=f"Asha Rao {n}",
        contact_email=f"asha{n}{tag}@personal.test",
        phone=PHONE,
        headline="Backend engineer, payments",
        current_company="Elsewhere Ltd",
        country="IN",
    )
    db.add(profile)
    await db.flush()
    match = Match(
        profile_id=profile.id,
        job_id=job_id,
        status=MatchStatus.KEPT.value,
        label="fit",
        score=0.9,
        headline_reason='Built payment APIs for six years [profile: "payments"]',
        reasons=["Has run Postgres at scale", "Led a team of four"],
        gaps=[],
        to_check=[],
        appeal="A new ledger built from scratch.",
    )
    db.add(match)
    await db.flush()
    return Person(user.id, profile.id, email, f"asha{n}{tag}@personal.test", match.id)


async def make_world(
    db: AsyncSession, *, name: str = "Acme", domain: str = "acme.com", people: int = 3
) -> World:
    org_id, _ = await make_org(db, name, domain, f"meera@{domain}")
    company = Company(name=name, domain=domain)
    db.add(company)
    await db.flush()
    job = Job(
        company_id=company.id,
        title="Senior Backend Engineer",
        description="Build it.",
        content_hash=uuid.uuid4().hex,
    )
    db.add(job)
    await db.flush()
    role = Role(
        organization_id=org_id,
        title="Senior Backend Engineer",
        raw_description="Build it.",
        job_id=job.id,
        status="open",
    )
    db.add(role)
    await db.flush()
    world = World(org_id, f"meera@{domain}", role.id, job.id)
    for n in range(people):
        world.people.append(await make_person(db, n, job.id, domain.split(".")[0]))
    db.add(Shortlist(role_id=role.id, entries=[p.match_id for p in world.people], status="done"))
    await db.flush()
    return world


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> ConsoleEmailSender:
    """Every email the intros code sends lands here."""
    sender = ConsoleEmailSender(default_sender="intros@test.local")
    monkeypatch.setattr("app.companies.intros.service.get_email_sender", lambda: sender)
    return sender


@pytest.fixture(autouse=True)
def _fresh_settings() -> None:
    get_intro_settings.cache_clear()
