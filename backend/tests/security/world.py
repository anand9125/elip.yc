"""A populated world for the security suite.

Two candidates (A owns everything interesting, B is the curious neighbour),
an approved organization with an owner and a plain member, a second approved
organization, a pending organization, and an admin. Candidate A has a
profile, a resume, an approved tailored resume and a draft, a preference, an
employer block, a match and a match run, a conversation, a notification, an
introduction from organization A (accepted), a hosted application, and the
hire that came of it with a refund request and a prior-contact claim.

Every private value of candidate A is planted with a recognisable marker so
the privacy fuzz tests can look for it in any company-side response.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.models import Conversation
from app.companies.models import Introduction, Organization, OrgMember, Role, Shortlist
from app.contracts import MatchStatus
from app.core.auth_models import User
from app.core.files import get_file_store
from app.delivery.models import Notification, TailoredResume
from app.jobs.models import Company, Job
from app.matching.models import Match, MatchRun, TrackedApplication
from app.people.models import EmployerBlock, Preference, Profile, Resume

# Private values of candidate A. None may reach a company before consent.
SECRET_NAME = "Zephyrine Quillfeather"
SECRET_SIGNIN_EMAIL = "zephyrine.signin@mail.test"
SECRET_CONTACT_EMAIL = "zq.private@personal.test"
SECRET_PHONE = "+91 77665 43210"
SECRET_LINK = "https://github.com/zq-secret-handle"
SECRET_FLOOR = 9_876_543
SECRET_DEALBREAKER = "never-work-at-Blorbcorp"
SECRET_BLOCKED = "blocked-employer-secret.test"
SECRET_CHAT = "my secret chat line about Gloopwidget"
PRIMARY_PDF = b"%PDF-1.4 primary resume ZQ-RESUME-BYTES"
TAILORED_PDF = b"%PDF-1.4 tailored resume ZQ-TAILORED-BYTES"

PRIVATE_VALUES = (
    SECRET_NAME,
    SECRET_SIGNIN_EMAIL,
    SECRET_CONTACT_EMAIL,
    SECRET_PHONE,
    "7766543210",  # the phone's digits
    "zq-secret-handle",
    str(SECRET_FLOOR),
    SECRET_DEALBREAKER,
    SECRET_BLOCKED,
    SECRET_CHAT,
    "ZQ-RESUME-BYTES",
    "ZQ-TAILORED-BYTES",
)


# Private values of candidate B, who is shortlisted by organization A but has
# not said yes to anything: the wall tests look for these.
B_NAME = "Bartholomew Nightjar"
B_SIGNIN_EMAIL = "bob.neighbour@mail.test"
B_CONTACT_EMAIL = "bn.private@personal.test"
B_PHONE = "+91 55443 32211"
B_LINK = "https://linkedin.com/in/bn-secret-handle"
B_FLOOR = 8_765_432
B_DEALBREAKER = "never-work-at-Snorkcorp"
B_BLOCKED = "bn-blocked-employer.test"
B_CHAT = "bn secret chat about Wibblewob"
B_PRIVATE_VALUES = (
    B_NAME,
    "Nightjar",
    B_SIGNIN_EMAIL,
    B_CONTACT_EMAIL,
    B_PHONE,
    "5544332211",
    "bn-secret-handle",
    str(B_FLOOR),
    "8,765,432",
    B_DEALBREAKER,
    B_BLOCKED,
    B_CHAT,
    "BN-RESUME-BYTES",
)


def as_(email: str, role: str | None = None) -> dict[str, str]:
    headers = {"X-Dev-User": email}
    if role:
        headers["X-Dev-Role"] = role
    return headers


@dataclass
class World:
    # people
    cand_a: str = SECRET_SIGNIN_EMAIL
    cand_b: str = "bob.neighbour@mail.test"
    owner_a: str = "owner@acme.test"
    member_a: str = "member@acme.test"
    owner_b: str = "owner@rival.test"
    pending: str = "owner@waiting.test"
    admin: str = "admin@kith.test"
    # ids
    ids: dict[str, str] = field(default_factory=dict)
    user_ids: dict[str, uuid.UUID] = field(default_factory=dict)

    def id(self, name: str) -> str:
        return self.ids[name]


async def _user(db: AsyncSession, email: str, name: str, role: str = "candidate") -> User:
    user = User(email=email, name=name, role=role)
    db.add(user)
    await db.flush()
    return user


async def _org(db: AsyncSession, name: str, domain: str, access: str) -> Organization:
    org = Organization(name=name, domain=domain, access=access, description=f"{name} builds.")
    db.add(org)
    await db.flush()
    return org


async def _candidate(
    db: AsyncSession, email: str, name: str, contact: str, phone: str, job_id: uuid.UUID, tag: str
) -> tuple[User, Profile, Match, TailoredResume, TailoredResume]:
    user = await _user(db, email, name)
    profile = Profile(
        user_id=user.id,
        full_name=name,
        contact_email=contact,
        phone=phone,
        links=[SECRET_LINK] if tag == "a" else [B_LINK],
        headline="Backend engineer, payments",
        current_company="Elsewhere Ltd",
        country="IN",
        visibility="visible",
    )
    db.add(profile)
    await db.flush()
    store = get_file_store()
    key = f"resumes/{profile.id}/cv.pdf"
    await store.put(
        key,
        PRIMARY_PDF if tag == "a" else b"%PDF-1.4 BN-RESUME-BYTES",
        content_type="application/pdf",
    )
    db.add(
        Resume(
            profile_id=profile.id,
            file_key=key,
            file_name="cv.pdf",
            is_primary=True,
            parse_status="done",
        )
    )
    tkey = f"tailored-resumes/{profile.id}/t.pdf"
    await store.put(
        tkey,
        TAILORED_PDF if tag == "a" else b"%PDF-1.4 BN-TAILORED",
        content_type="application/pdf",
    )
    approved = TailoredResume(
        profile_id=profile.id,
        job_id=job_id,
        edits=[{"section": "summary", "before": "a", "after": "b", "reason": "fit"}],
        status="approved",
        draft_status="done",
        file_key=tkey,
    )
    draft = TailoredResume(
        profile_id=profile.id,
        job_id=job_id,
        edits=[{"section": "summary", "before": "a", "after": "b", "reason": "fit"}],
        status="draft",
        draft_status="done",
    )
    match = Match(
        profile_id=profile.id,
        job_id=job_id,
        status=MatchStatus.KEPT.value,
        label="fit",
        score=0.9,
        headline_reason="Built payment APIs",
        reasons=["Has run Postgres at scale"],
        gaps=[],
        to_check=[],
        appeal="A new ledger.",
    )
    db.add_all([approved, draft, match])
    await db.flush()
    return user, profile, match, approved, draft


async def build_world(db: AsyncSession, client: httpx.AsyncClient) -> World:
    w = World()
    org_a = await _org(db, "Acme", "acme.test", "approved")
    org_b = await _org(db, "Rival", "rival.test", "approved")
    org_c = await _org(db, "Waiting", "waiting.test", "pending")
    owner_a = await _user(db, w.owner_a, "Olive Owner", "company_member")
    member_a = await _user(db, w.member_a, "Mel Member", "company_member")
    member2_a = await _user(db, "member2@acme.test", "Max Member", "company_member")
    owner_b = await _user(db, w.owner_b, "Rex Rival", "company_member")
    pending = await _user(db, w.pending, "Pat Pending", "company_member")
    admin = await _user(db, w.admin, "Ada Admin", "admin")
    db.add_all(
        [
            OrgMember(organization_id=org_a.id, user_id=owner_a.id, role="owner"),
            OrgMember(organization_id=org_a.id, user_id=member_a.id, role="member"),
            OrgMember(organization_id=org_a.id, user_id=member2_a.id, role="member"),
            OrgMember(organization_id=org_b.id, user_id=owner_b.id, role="owner"),
            OrgMember(organization_id=org_c.id, user_id=pending.id, role="owner"),
        ]
    )
    company = Company(name="Acme", domain="acme.test", is_customer=True)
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
        skills=["Python"],
        content_hash=uuid.uuid4().hex,
    )
    db.add(job)
    await db.flush()
    role = Role(
        organization_id=org_a.id,
        created_by=owner_a.id,
        title="Senior Backend Engineer",
        raw_description="Build the ledger.",
        job_id=job.id,
        status="open",
    )
    role_b = Role(
        organization_id=org_b.id,
        created_by=owner_b.id,
        title="Rival role",
        raw_description="Rival.",
        status="draft",
    )
    db.add_all([role, role_b])
    await db.flush()

    user_a, prof_a, match_a, tail_a, draft_a = await _candidate(
        db, w.cand_a, SECRET_NAME, SECRET_CONTACT_EMAIL, SECRET_PHONE, job.id, "a"
    )
    user_b, prof_b, match_b, _, _ = await _candidate(
        db, w.cand_b, B_NAME, B_CONTACT_EMAIL, B_PHONE, job.id, "b"
    )
    db.add_all(
        [
            Preference(
                profile_id=prof_b.id,
                kind="dealbreaker",
                dimension="other",
                operator="matches",
                value=B_DEALBREAKER,
                weight=1.0,
                statement=B_DEALBREAKER,
                active=True,
            ),
            Preference(
                profile_id=prof_b.id,
                kind="dealbreaker",
                dimension="salary",
                operator="gte",
                value={"amount": B_FLOOR, "currency": "INR"},
                weight=1.0,
                statement=f"At least {B_FLOOR} a year",
                active=True,
            ),
            EmployerBlock(profile_id=prof_b.id, company_domain=B_BLOCKED),
        ]
    )
    db.add(Shortlist(role_id=role.id, entries=[match_a.id, match_b.id], status="done"))
    pref = Preference(
        profile_id=prof_a.id,
        kind="dealbreaker",
        dimension="other",
        operator="matches",
        value=SECRET_DEALBREAKER,
        weight=1.0,
        statement=SECRET_DEALBREAKER,
        active=True,
    )
    pref_floor = Preference(
        profile_id=prof_a.id,
        kind="dealbreaker",
        dimension="salary",
        operator="gte",
        value={"amount": SECRET_FLOOR, "currency": "INR"},
        weight=1.0,
        statement=f"At least {SECRET_FLOOR} a year",
        active=True,
    )
    block = EmployerBlock(profile_id=prof_a.id, company_domain=SECRET_BLOCKED)
    run = MatchRun(subject_kind="profile", subject_id=prof_a.id, trigger="on_demand", counts={})
    conv = Conversation(user_id=user_a.id, side="candidate", title="chat")
    conv_b = Conversation(user_id=user_b.id, side="candidate", title="chat")
    note = Notification(user_id=user_a.id, kind="match_new", payload={"x": 1})
    tracked = TrackedApplication(
        user_id=user_a.id,
        company="Pixelcraft",
        role="Designer",
        stage="applied",
        stage_at=datetime.now(UTC),
    )
    db.add(tracked)
    db.add_all([pref, pref_floor, block, run, conv, conv_b, note])
    await db.flush()
    from app.agent.models import Message

    db.add(Message(conversation_id=conv.id, role="user", content=SECRET_CHAT))
    db.add(Message(conversation_id=conv_b.id, role="user", content=B_CHAT))
    await db.commit()

    # Through the API, so every row is shaped the way the product makes it.
    oa, ca = as_(w.owner_a), as_(w.cand_a)
    r = await client.post(
        "/api/companies/introductions",
        json={"role_id": str(role.id), "profile_id": str(prof_a.id), "note": "hi"},
        headers=oa,
    )
    assert r.status_code in (200, 201), r.text
    intro_id = r.json()["id"]
    r = await client.post(f"/api/introductions/{intro_id}/accept", headers=ca)
    assert r.status_code == 200, r.text
    r = await client.post("/api/applications", json={"job_id": str(job.id)}, headers=ca)
    assert r.status_code in (200, 201), r.text
    application_id = r.json()["id"]
    r = await client.post(
        "/api/companies/hires",
        json={
            "introduction_id": intro_id,
            "offer_signed_date": str(datetime.now(UTC).date()),
            "start_date": str(datetime.now(UTC).date()),
            "base_salary": 3_000_000,
            "currency": "INR",
        },
        headers=oa,
    )
    assert r.status_code == 201, r.text
    hire_id = r.json()["id"]
    r = await client.post(
        f"/api/companies/hires/{hire_id}/refunds",
        json={"reason": "resigned", "left_on": str(datetime.now(UTC).date())},
        headers=oa,
    )
    refund_id = r.json()["id"] if r.status_code == 201 else str(uuid.uuid4())
    r = await client.post(
        "/api/companies/hires/claims",
        data={"introduction_id": intro_id, "kind": "applied", "contact_on": "2025-01-01"},
        files={"evidence_file": ("e.txt", b"we met before", "text/plain")},
        headers=oa,
    )
    claim_id = r.json()["id"] if r.status_code == 201 else str(uuid.uuid4())
    r = await client.post("/api/agent/company/conversations", json={}, headers=oa)
    assert r.status_code == 201, r.text
    company_conv_id = r.json()["id"]
    r = await client.post(
        f"/api/companies/organizations/{org_a.id}/invitations",
        json={"email": "newbie@acme.test"},
        headers=oa,
    )
    assert r.status_code < 300, r.text
    r = await client.get(f"/api/companies/organizations/{org_a.id}/invitations", headers=oa)
    assert r.status_code == 200 and r.json(), r.text
    invitation_id = r.json()[0]["id"]

    slug = (await client.get(f"/api/companies/roles/{role.id}/public-page", headers=oa)).json()
    w.ids = {
        "org_a": str(org_a.id),
        "org_b": str(org_b.id),
        "org_c": str(org_c.id),
        "role": str(role.id),
        "role_b": str(role_b.id),
        "job": str(job.id),
        "profile_a": str(prof_a.id),
        "profile_b": str(prof_b.id),
        "match_b": str(match_b.id),
        "resume_a": "",
        "pref_a": str(pref.id),
        "block_a": SECRET_BLOCKED,
        "match_a": str(match_a.id),
        "tracked_a": str(tracked.id),
        "run_a": str(run.id),
        "conv_a": str(conv.id),
        "company_conv_a": company_conv_id,
        "notification_a": str(note.id),
        "tailored_a": str(tail_a.id),
        "draft_a": str(draft_a.id),
        "intro_a": intro_id,
        "application_a": application_id,
        "hire_a": hire_id,
        "refund_a": refund_id,
        "claim_a": claim_id,
        "invitation_a": invitation_id,
        "member_a_user": str(member_a.id),
        "member2_a_user": str(member2_a.id),
        "slug": (slug or {}).get("slug") or "",
    }
    from sqlalchemy import select

    w.ids["resume_a"] = str(
        await db.scalar(select(Resume.id).where(Resume.profile_id == prof_a.id))
    )
    w.user_ids = {
        "cand_a": user_a.id,
        "cand_b": user_b.id,
        "owner_a": owner_a.id,
        "member_a": member_a.id,
        "admin": admin.id,
    }
    _ = Introduction  # imported for readers: the intro is created through the API
    return w
