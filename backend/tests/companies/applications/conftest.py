"""An approved organization with an open hosted role, and candidates with a
primary resume and an approved tailored resume for that job."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.models import Organization, OrgMember, Role, Shortlist
from app.contracts import MatchStatus
from app.core.auth_models import User
from app.core.email import ConsoleEmailSender
from app.core.files import get_file_store
from app.delivery.models import TailoredResume
from app.jobs import public
from app.jobs.models import Company, Job
from app.matching.models import Match
from app.people.models import Profile, Resume

PHONE = "+91 98450 12345"
PRIMARY_PDF = b"%PDF-1.4 primary resume of the candidate"
TAILORED_PDF = b"%PDF-1.4 tailored resume for this job"


@dataclass
class Person:
    n: int
    user_id: uuid.UUID
    profile_id: uuid.UUID
    email: str
    contact_email: str
    name: str
    tailored_id: uuid.UUID
    draft_id: uuid.UUID  # an unapproved draft for the same job


@dataclass
class World:
    org_id: uuid.UUID
    member_id: uuid.UUID
    member_email: str
    role_id: uuid.UUID
    job_id: uuid.UUID
    people: list[Person] = field(default_factory=list)


def as_(email: str) -> dict[str, str]:
    return {"X-Dev-User": email}


async def make_person(db: AsyncSession, n: int, job_id: uuid.UUID, tag: str) -> Person:
    email = f"cand{n}{tag}@mail.test"
    user = User(email=email, name=f"Cand {n}")
    db.add(user)
    await db.flush()
    name = f"Asha Rao{n}{tag}"
    profile = Profile(
        user_id=user.id,
        full_name=name,
        contact_email=f"asha{n}{tag}@personal.test",
        phone=PHONE,
        headline="Backend engineer, payments",
        current_company="Elsewhere Ltd",
        country="IN",
    )
    db.add(profile)
    await db.flush()
    store = get_file_store()
    key = f"resumes/{profile.id}/cv.pdf"
    await store.put(key, PRIMARY_PDF, content_type="application/pdf")
    db.add(
        Resume(
            profile_id=profile.id,
            file_key=key,
            file_name="asha-cv.pdf",
            is_primary=True,
            parse_status="done",
        )
    )
    tkey = f"tailored-resumes/{profile.id}/t{n}.pdf"
    await store.put(tkey, TAILORED_PDF, content_type="application/pdf")
    approved = TailoredResume(
        profile_id=profile.id,
        job_id=job_id,
        edits=[],
        status="approved",
        draft_status="done",
        file_key=tkey,
    )
    draft = TailoredResume(
        profile_id=profile.id, job_id=job_id, edits=[], status="draft", draft_status="done"
    )
    db.add_all([approved, draft])
    await db.flush()
    return Person(
        n, user.id, profile.id, email, f"asha{n}{tag}@personal.test", name, approved.id, draft.id
    )


async def make_world(
    db: AsyncSession,
    *,
    name: str = "Acme",
    domain: str = "acme.com",
    people: int = 3,
    shortlisted: int = 1,
) -> World:
    org = Organization(name=name, domain=domain, access="approved", description="We build ledgers.")
    member = User(email=f"meera@{domain}", name="Meera Kapoor", role="company_member")
    db.add_all([org, member])
    await db.flush()
    db.add(OrgMember(organization_id=org.id, user_id=member.id, role="owner"))
    company = Company(name=name, domain=domain, is_customer=True)
    db.add(company)
    await db.flush()
    job = Job(
        company_id=company.id,
        origin="hosted",
        title="Senior Backend Engineer",
        description="Build the ledger.",
        summary="Own the ledger APIs.",
        locations=["Bengaluru"],
        country_codes=["IN"],
        work_mode="hybrid",
        employment_type="full_time",
        seniority="senior",
        salary_min=4_000_000,
        salary_max=5_500_000,
        salary_currency="INR",
        skills=["Python", "PostgreSQL"],
        content_hash=uuid.uuid4().hex,
    )
    db.add(job)
    await db.flush()
    role = Role(
        organization_id=org.id,
        created_by=member.id,
        title="Senior Backend Engineer",
        raw_description="Build the ledger.",
        job_id=job.id,
        status="open",
    )
    db.add(role)
    await db.flush()
    world = World(org.id, member.id, member.email, role.id, job.id)
    for n in range(people):
        world.people.append(await make_person(db, n, job.id, domain.split(".")[0]))
    entries = []
    for p in world.people[:shortlisted]:
        match = Match(
            profile_id=p.profile_id,
            job_id=job.id,
            status=MatchStatus.KEPT.value,
            label="fit",
            score=0.9,
            headline_reason="Built payment APIs",
            reasons=[],
            gaps=[],
            to_check=[],
        )
        db.add(match)
        await db.flush()
        entries.append(match.id)
    db.add(Shortlist(role_id=role.id, entries=entries, status="done"))
    await db.flush()
    return world


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> ConsoleEmailSender:
    sender = ConsoleEmailSender(default_sender="apps@test.local")
    monkeypatch.setattr("app.companies.intros.service.get_email_sender", lambda: sender)
    return sender


@pytest.fixture(autouse=True)
def _limiter() -> None:
    public.limiter.reset()
