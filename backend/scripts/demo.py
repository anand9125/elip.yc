"""`make demo` and `make demo-reset`: a ready-to-test world on both sides.

    uv run python -m scripts.demo build    # idempotent: reset, then write it again
    uv run python -m scripts.demo reset    # remove the demo world only
    uv run python -m scripts.demo check    # count the demo rows left (0 after reset)

Everything is written straight to the tables from the prepared data in
``scripts/demo/world.json`` and the fixed ids below. No model is called and
no job is queued, so ``make demo`` never spends money, on any provider.

What is demo data:

* every user whose email ends in ``@demo.example.com`` (and everything they
  own: profiles, matches, chats, notifications, sessions, sign-in codes);
* the two demo organizations and everything under them (roles, shortlists,
  introductions, applications, hires, invoices, ledger lines);
* the demo ``companies`` rows and their jobs.

``reset`` deletes exactly those, plus audit rows about them, and nothing else.
The invoice counter (``invoice_sequences``) is never touched: demo invoices use
numbers from 9901 up.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as _all_models  # noqa: F401
from app.agent.models import Conversation, MemoryEvent, Message
from app.companies.applications.models import RoleApplication
from app.companies.explain import service as explain_service
from app.companies.explain.models import CompanyExplanationRow
from app.companies.hires import terms as hire_terms
from app.companies.hires.models import (
    HireInvoice,
    HireLedgerEntry,
    HireRefundRequest,
    PriorContactClaim,
)
from app.companies.models import (
    Hire,
    Introduction,
    Organization,
    OrgMember,
    Role,
    Shortlist,
    ShortlistFeedback,
)
from app.core.audit_models import AuditLog
from app.core.auth_models import OtpCode, User
from app.core.config import get_settings
from app.core.db import dispose_engine, session_scope
from app.core.files import get_file_store
from app.delivery.digest.models import DigestSettings
from app.delivery.models import Application, Digest, Notification, TailoredResume
from app.jobs.models import Company, Job
from app.matching.models import Match, MatchFeedback, MatchRun
from app.people import service as people_service
from app.people.models import (
    Preference,
    Profile,
    ProfileEducation,
    ProfileExperience,
    ProfileSkill,
    Resume,
)

DOMAIN = "demo.example.com"
WORLD = Path(__file__).resolve().parent / "demo" / "world.json"
_NS = uuid.UUID("5d1f0b7e-2c43-4f6a-9a51-0de30c0de000")
INVOICE_SEQ_START = 9901


def did(*parts: str) -> uuid.UUID:
    """The fixed id of a demo row: the same on every build."""
    return uuid.uuid5(_NS, "demo:" + ":".join(parts))


def email(key: str) -> str:
    return f"{key.replace('_', '.')}@{DOMAIN}"


def _sha(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def load_world() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(WORLD.read_text())
    return data


# --- reset ---------------------------------------------------------------------------


async def demo_scope(session: AsyncSession) -> dict[str, list[uuid.UUID]]:
    """The ids that make up the demo world right now (including rows people added)."""
    world = load_world()
    users = list(
        (await session.scalars(select(User.id).where(User.email.like(f"%@{DOMAIN}")))).all()
    )
    org_ids = [
        did("org", world["org"]["approved"]["key"]),
        did("org", world["org"]["pending"]["key"]),
    ]
    orgs = list(
        (await session.scalars(select(Organization.id).where(Organization.id.in_(org_ids)))).all()
    )
    company_ids = [did("company", c["key"]) for c in world["public_companies"]]
    company_ids.append(did("company", world["org"]["approved"]["key"]))
    companies = list(
        (await session.scalars(select(Company.id).where(Company.id.in_(company_ids)))).all()
    )
    profiles = list(
        (await session.scalars(select(Profile.id).where(Profile.user_id.in_(users)))).all()
    )
    jobs = list((await session.scalars(select(Job.id).where(Job.company_id.in_(companies)))).all())
    roles = list(
        (await session.scalars(select(Role.id).where(Role.organization_id.in_(orgs)))).all()
    )
    return {
        "users": users,
        "orgs": orgs,
        "companies": companies,
        "profiles": profiles,
        "jobs": jobs,
        "roles": roles,
    }


async def reset(session: AsyncSession) -> dict[str, int]:
    """Delete the demo world. Returns rows deleted per kind."""
    scope = await demo_scope(session)
    users, orgs, profiles, jobs = scope["users"], scope["orgs"], scope["profiles"], scope["jobs"]
    every = [i for ids in scope.values() for i in ids]
    out: dict[str, int] = {}

    async def run(name: str, stmt: Any) -> None:
        result = await session.execute(stmt)
        out[name] = out.get(name, 0) + (result.rowcount or 0)  # type: ignore[attr-defined]

    hires = list(
        (await session.scalars(select(Hire.id).where(Hire.organization_id.in_(orgs)))).all()
    )
    # The ledger is append-only by trigger; lift it for this transaction only.
    await session.execute(text("ALTER TABLE hire_ledger DISABLE TRIGGER hire_ledger_append_only"))
    await run(
        "hire_ledger", delete(HireLedgerEntry).where(HireLedgerEntry.organization_id.in_(orgs))
    )
    await session.execute(text("ALTER TABLE hire_ledger ENABLE TRIGGER hire_ledger_append_only"))
    await run(
        "hire_refund_requests",
        delete(HireRefundRequest).where(HireRefundRequest.hire_id.in_(hires)),
    )
    await run("hire_invoices", delete(HireInvoice).where(HireInvoice.organization_id.in_(orgs)))
    await run("hires", delete(Hire).where(Hire.id.in_(hires)))
    await run(
        "prior_contact_claims",
        delete(PriorContactClaim).where(PriorContactClaim.organization_id.in_(orgs)),
    )
    await run("match_runs", delete(MatchRun).where(MatchRun.subject_id.in_(profiles + jobs)))
    await run("organizations", delete(Organization).where(Organization.id.in_(orgs)))
    await run("users", delete(User).where(User.id.in_(users)))
    await run("companies", delete(Company).where(Company.id.in_(scope["companies"])))
    await run("otp_codes", delete(OtpCode).where(OtpCode.email.like(f"%@{DOMAIN}")))
    await run(
        "audit_log",
        delete(AuditLog).where(or_(AuditLog.actor_id.in_(users), AuditLog.entity_id.in_(every))),
    )
    return {k: v for k, v in out.items() if v}


async def remaining(session: AsyncSession) -> dict[str, int]:
    """Demo rows still in the database, by table. All zero after ``reset``."""
    scope = await demo_scope(session)
    counts = {k: len(v) for k, v in scope.items()}
    counts["otp_codes"] = (
        await session.scalar(
            select(func.count()).select_from(OtpCode).where(OtpCode.email.like(f"%@{DOMAIN}"))
        )
        or 0
    )
    counts["hires"] = (
        await session.scalar(
            select(func.count()).select_from(Hire).where(Hire.organization_id.in_(scope["orgs"]))
        )
        or 0
    )
    return counts


# --- build ---------------------------------------------------------------------------


@dataclass
class Built:
    users: dict[str, User] = field(default_factory=dict)
    profiles: dict[str, Profile] = field(default_factory=dict)
    preferences: dict[str, list[Preference]] = field(default_factory=dict)
    jobs: dict[str, Job] = field(default_factory=dict)
    matches: dict[tuple[str, str], Match] = field(default_factory=dict)
    roles: dict[str, Role] = field(default_factory=dict)
    intros: dict[str, Introduction] = field(default_factory=dict)


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _job_row(
    key: str, company_id: uuid.UUID, j: dict[str, Any], *, hosted: bool, now: datetime
) -> Job:
    lo, hi, cur = j["salary"]
    return Job(
        id=did("job", key),
        company_id=company_id,
        external_id=f"demo-{key}",
        url=None,
        title=j["title"],
        description=j["description"],
        locations=j["locations"],
        country_codes=j["countries"],
        work_mode=j["work_mode"],
        seniority=j["seniority"],
        employment_type="full_time",
        role_type=j["role_type"],
        salary_min=lo,
        salary_max=hi,
        salary_currency=cur,
        industry=j.get("industry"),
        skills=j["skills"],
        summary=j["description"].split(". ")[0] + ".",
        content_hash=_sha(j),
        posted_at=now - timedelta(days=5),
        first_seen=now - timedelta(days=5),
        last_seen=now,
        origin="hosted" if hosted else "public",
    )


def _tiny_pdf(lines: list[str]) -> bytes:
    """A small valid PDF with the given lines, so the resume download works."""
    body = (
        "BT /F1 11 Tf 50 780 Td 14 TL "
        + " ".join(
            "(" + ln.replace("\\", "").replace("(", "").replace(")", "") + ") '" for ln in lines
        )
        + " ET"
    )
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for n, obj in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


async def _people(session: AsyncSession, world: dict[str, Any], b: Built, now: datetime) -> None:
    for s in world["staff"]:
        u = User(id=did("user", s["key"]), email=email(s["key"]), name=s["name"], role=s["role"])
        session.add(u)
        b.users[s["key"]] = u
    store = get_file_store()
    for c in world["candidates"]:
        key = c["key"]
        u = User(id=did("user", key), email=email(key), name=c["name"], role="candidate")
        session.add(u)
        b.users[key] = u
        p = Profile(
            id=did("profile", key),
            user_id=u.id,
            full_name=c["name"],
            contact_email=email(key),
            phone="+00 0000 000000",
            links=[f"https://{key}.demo.example.com"],
            headline=c["headline"],
            summary=c["summary"],
            years_experience=c["years"],
            seniority=c["seniority"],
            current_title=c["title"],
            current_company=c["company"],
            location=c["location"],
            country=c["country"],
            work_authorization=c["auth"],
            visibility="visible",
            content_hash=_sha(c),
        )
        session.add(p)
        b.profiles[key] = p
        await session.flush()
        for n, e in enumerate(c["experience"]):
            session.add(
                ProfileExperience(
                    id=did("exp", key, str(n)),
                    profile_id=p.id,
                    position=n,
                    company=e["company"],
                    title=e["title"],
                    start_date=_date(e.get("start")),
                    end_date=_date(e.get("end")),
                    is_current=bool(e.get("current")),
                    bullets=e["bullets"],
                    location=c["location"],
                )
            )
        for n, ed in enumerate(c["education"]):
            session.add(
                ProfileEducation(
                    id=did("edu", key, str(n)),
                    profile_id=p.id,
                    position=n,
                    institution=ed["institution"],
                    degree=ed["degree"],
                    field=ed["field"],
                    start_year=ed["start"],
                    end_year=ed["end"],
                )
            )
        for n, sk in enumerate(c["skills"]):
            session.add(
                ProfileSkill(
                    id=did("skill", key, str(n)),
                    profile_id=p.id,
                    position=n,
                    name=sk,
                    normalized_name=sk.strip().lower(),
                )
            )
        pdf = _tiny_pdf([c["name"], c["headline"], "", c["summary"], "", "Demo resume."])
        file_key = f"resumes/{p.id}/{did('resume', key)}.pdf"
        await store.put(file_key, pdf, content_type="application/pdf")
        session.add(
            Resume(
                id=did("resume", key),
                profile_id=p.id,
                file_key=file_key,
                file_name=f"{c['name'].replace(' ', '_')}_resume.pdf",
                content_type="application/pdf",
                size_bytes=len(pdf),
                sha256=hashlib.sha256(pdf).hexdigest(),
                parsed_text=f"{c['name']}\n{c['headline']}\n{c['summary']}",
                is_primary=True,
                parse_status="done",
                parsed_at=now - timedelta(days=10),
                parse_prompt_version="demo",
            )
        )
        prefs = []
        for n, r in enumerate(c["rules"]):
            pref = Preference(
                id=did("pref", key, str(n)),
                profile_id=p.id,
                kind=r["kind"],
                dimension=r["dimension"],
                operator=r["operator"],
                value=r["value"],
                weight=r.get("weight", 1.0),
                statement=r["statement"],
                active=True,
            )
            session.add(pref)
            prefs.append(pref)
        b.preferences[key] = prefs
        session.add(
            DigestSettings(
                id=did("digest_settings", key),
                profile_id=p.id,
                enabled=True,
                hour=7,
                timezone="UTC",
                next_due_at=(now + timedelta(days=1)).replace(
                    hour=7, minute=0, second=0, microsecond=0
                ),
                last_enqueued_date=now.date(),
            )
        )
    await session.flush()


async def _jobs_and_matches(
    session: AsyncSession, world: dict[str, Any], b: Built, now: datetime
) -> None:
    by_key = {}
    for c in world["public_companies"]:
        row = Company(
            id=did("company", c["key"]),
            name=c["name"],
            domain=f"{c['key']}-demo.example.com",
            industry=c["industry"],
            size=c["size"],
            is_customer=False,
        )
        session.add(row)
        by_key[c["key"]] = row
    await session.flush()
    for j in world["public_jobs"]:
        j = {
            **j,
            "industry": next(
                c["industry"] for c in world["public_companies"] if c["key"] == j["company"]
            ),
        }
        job = _job_row(j["key"], by_key[j["company"]].id, j, hosted=False, now=now)
        session.add(job)
        b.jobs[j["key"]] = job
    await session.flush()
    runs: dict[str, MatchRun] = {}
    for c in world["candidates"]:
        run = MatchRun(
            id=did("run", c["key"]),
            subject_kind="profile",
            subject_id=b.profiles[c["key"]].id,
            trigger="daily",
            counts={"demo": True},
            cost_usd=0,
            duration_ms=0,
            started_at=now - timedelta(hours=3),
            finished_at=now - timedelta(hours=3),
        )
        session.add(run)
        runs[c["key"]] = run
    await session.flush()
    for m in world["candidate_matches"]:
        await _match(session, b, m, b.jobs[m["job"]].id, runs[m["cand"]].id)
    # L4: the run's summary agrees with the matches it holds ("3 kept, 1 set aside").
    for key, run in runs.items():
        mine = [m for m in world["candidate_matches"] if m["cand"] == key]
        kept = sum(1 for m in mine if m["status"] == "kept")
        run.counts = {
            "demo": True,
            "eligible": len(mine),
            "judged": len(mine),
            "kept": kept,
            "ruled_out": len(mine) - kept,
        }
    await session.flush()


async def _match(
    session: AsyncSession, b: Built, m: dict[str, Any], job_id: uuid.UUID, run_id: uuid.UUID | None
) -> Match:
    cand = m["cand"]
    rule = m.get("rule")
    row = Match(
        id=did("match", cand, str(job_id)),
        profile_id=b.profiles[cand].id,
        job_id=job_id,
        run_id=run_id,
        status=m["status"],
        label=m.get("label"),
        score=m.get("score"),
        headline_reason=m["headline"],
        reasons=m.get("reasons", []),
        gaps=m.get("gaps", []),
        to_check=m.get("to_check", []),
        appeal=m.get("appeal"),
        ruled_out_by=b.preferences[cand][rule].id if rule is not None else None,
        ruled_out_reason=m.get("reason"),
        version=1,
    )
    session.add(row)
    b.matches[(cand, str(job_id))] = row
    if m.get("feedback"):
        await session.flush()
        session.add(
            MatchFeedback(
                id=did("feedback", str(row.id)),
                match_id=row.id,
                actor_id=b.users[cand].id,
                action=m["feedback"],
            )
        )
    return row


async def _companies(session: AsyncSession, world: dict[str, Any], b: Built, now: datetime) -> None:
    a, p = world["org"]["approved"], world["org"]["pending"]
    company = Company(
        id=did("company", a["key"]),
        name=a["name"],
        domain=a["domain"],
        industry=a["industry"],
        size="51-200",
        is_customer=True,
    )
    session.add(company)
    await session.flush()
    org = Organization(
        id=did("org", a["key"]),
        name=a["name"],
        domain=a["domain"],
        access="approved",
        company_id=company.id,
        description=a["description"],
        allow_any_email_domain=True,
        decision_reason="Demo company, approved by the demo admin.",
        decided_at=now - timedelta(days=30),
    )
    pending = Organization(
        id=did("org", p["key"]),
        name=p["name"],
        domain=p["domain"],
        access="pending",
        note=p["note"],
        allow_any_email_domain=True,
    )
    session.add_all([org, pending])
    await session.flush()
    session.add_all(
        [
            OrgMember(
                id=did("member", "nw_owner"),
                organization_id=org.id,
                user_id=b.users["nw_owner"].id,
                role="owner",
            ),
            OrgMember(
                id=did("member", "nw_member"),
                organization_id=org.id,
                user_id=b.users["nw_member"].id,
                role="member",
            ),
            OrgMember(
                id=did("member", "bb_owner"),
                organization_id=pending.id,
                user_id=b.users["bb_owner"].id,
                role="owner",
            ),
        ]
    )
    await session.flush()

    owner = b.users["nw_owner"].id
    for r in world["roles"]:
        lo, hi, cur = r["salary"]
        fields = {
            "title": r["title"],
            "seniority": r["seniority"],
            "work_mode": r["work_mode"],
            "employment_type": "full_time",
            "locations": r["locations"],
            "country_codes": r["countries"],
            "salary_min": lo,
            "salary_max": hi,
            "salary_currency": cur,
            "role_type": r["role_type"],
            "industry": r["industry"],
            "skills": r["skills"],
            "summary": r["description"].split(". ")[0] + ".",
        }
        job_id = None
        if r["status"] != "draft":
            job = _job_row(
                r["key"], company.id, {**r, "industry": r["industry"]}, hosted=True, now=now
            )
            if r["status"] == "paused":
                job.closed_at = now - timedelta(days=2)
            session.add(job)
            await session.flush()
            job_id = job.id
            b.jobs[r["key"]] = job
        role = Role(
            id=did("role", r["key"]),
            organization_id=org.id,
            created_by=owner,
            title=r["title"],
            raw_description=r["description"],
            structured_role=fields,
            job_id=job_id,
            status=r["status"],
        )
        session.add(role)
        b.roles[r["key"]] = role
    await session.flush()

    for r in world["roles"]:
        if not r["shortlist"]:
            continue
        role, job = b.roles[r["key"]], b.jobs[r["key"]]
        run = MatchRun(
            id=did("run", r["key"]),
            subject_kind="job",
            subject_id=job.id,
            trigger="on_demand",
            counts={"demo": True},
            cost_usd=0,
            duration_ms=0,
            started_at=now - timedelta(hours=2),
            finished_at=now - timedelta(hours=2),
        )
        session.add(run)
        await session.flush()
        entries = []
        for n, cand in enumerate(r["shortlist"]):
            c = next(x for x in world["candidates"] if x["key"] == cand)
            m = await _match(
                session,
                b,
                {
                    "cand": cand,
                    "status": "kept",
                    "label": ["strong_fit", "fit", "stretch"][min(n, 2)],
                    "score": 0.9 - n * 0.12,
                    "headline": f"{c['title']} with {c['years']} years; the skills line up.",
                    "reasons": [f"{c['experience'][0]['bullets'][0]}"],
                    "gaps": [],
                    "to_check": ["Check notice period."],
                    "appeal": None,
                },
                job.id,
                run.id,
            )
            entries.append(m.id)
        await session.flush()
        session.add(
            Shortlist(
                id=did("shortlist", r["key"]),
                role_id=role.id,
                run_id=run.id,
                entries=entries,
                status="done",
                finished_at=now - timedelta(hours=2),
                cost_usd=0.0,
                duration_ms=0,
                counts={"demo": True},
            )
        )
    await session.flush()
    # One verdict from the member, so the feedback buttons show a state.
    session.add(
        ShortlistFeedback(
            id=did("sl_feedback", "r_backend", "farid"),
            role_id=b.roles["r_backend"].id,
            profile_id=b.profiles["farid"].id,
            match_id=b.matches[("farid", str(b.jobs["r_backend"].id))].id,
            created_by=b.users["nw_member"].id,
            verdict="not_a_fit",
            reason="We need more PostgreSQL depth.",
        )
    )
    await session.flush()


async def _explanations(session: AsyncSession, world: dict[str, Any], b: Built) -> None:
    """Company explanations from prepared text, stamped with the versions the
    explain module computes, so a read uses them and never calls a model."""
    for r in world["roles"]:
        role = b.roles[r["key"]]
        for cand in r["shortlist"]:
            c = next(x for x in world["candidates"] if x["key"] == cand)
            view = await people_service.get_profile_for_company(
                session, b.profiles[cand].id, role.organization_id
            )
            if view is None:
                continue
            prefs = await people_service.list_active_preferences(session, b.profiles[cand].id)
            exp = c["experience"][0]
            explanation = {
                "version": 1,
                "headline": f"{c['years']} years as {c['title']}; strong on {c['skills'][0]}.",
                "reasons": [
                    {
                        "text": f"Hands-on with {', '.join(c['skills'][:3])}.",
                        "evidence": ", ".join(c["skills"][:3]),
                    },
                    {"text": "Has shipped work like this before.", "evidence": exp["bullets"][0]},
                ],
                "to_check": [
                    {
                        "text": f"Check comfort with the {r['work_mode']} set-up.",
                        "evidence": r["work_mode"],
                    }
                ],
                "appeal": [],
                "wants": [],
                "dropped": 0,
                "prompt_version": "demo",
            }
            session.add(
                CompanyExplanationRow(
                    id=did("explain", r["key"], cand),
                    role_id=role.id,
                    profile_id=b.profiles[cand].id,
                    match_id=b.matches[(cand, str(b.jobs[r["key"]].id))].id,
                    person_version=explain_service.person_version(view, prefs),
                    role_hash=explain_service.role_hash(role),
                    prompt_version="demo",
                    explanation=explanation,
                )
            )
    await session.flush()


async def _intros_and_hires(session: AsyncSession, b: Built, now: datetime) -> None:
    member = b.users["nw_member"].id
    owner = b.users["nw_owner"].id
    backend, frontend = b.roles["r_backend"], b.roles["r_frontend"]

    def intro(key: str, role: Role, cand: str, status: str, **kw: Any) -> Introduction:
        row = Introduction(
            id=did("intro", key),
            role_id=role.id,
            profile_id=b.profiles[cand].id,
            match_id=b.matches[(cand, str(role.job_id))].id,
            requested_by=member,
            status=status,
            note="We liked your background and would like to talk.",
            **kw,
        )
        session.add(row)
        b.intros[key] = row
        return row

    intro("requested", backend, "asha", "requested", expires_at=now + timedelta(days=6))
    intro(
        "accepted",
        backend,
        "dev",
        "accepted",
        decided_at=now - timedelta(days=200),
        introduced_at=now - timedelta(days=200),
        expires_at=now - timedelta(days=193),
    )
    intro(
        "declined",
        frontend,
        "chloe",
        "declined",
        decided_at=now - timedelta(days=3),
        decline_reason="Not looking at frontend work.",
        expires_at=now + timedelta(days=4),
    )
    intro("expired", backend, "farid", "expired", expires_at=now - timedelta(days=1))
    intro(
        "accepted2",
        frontend,
        "elena",
        "accepted",
        decided_at=now - timedelta(days=40),
        introduced_at=now - timedelta(days=40),
        expires_at=now - timedelta(days=33),
    )
    await session.flush()

    for key, cand, payload_kind in (("requested", "asha", "introduction_requested"),):
        session.add(
            Notification(
                id=did("notif", key),
                user_id=b.users[cand].id,
                kind=payload_kind,
                payload={
                    "introduction_id": str(b.intros[key].id),
                    "company": "Northwind Labs (demo)",
                    "role_title": backend.title,
                    "reasons": [],
                    "appeal": None,
                    "note": b.intros[key].note,
                    "expires_at": (now + timedelta(days=6)).isoformat(),
                    "message": "Northwind Labs (demo) would like to meet you",
                },
            )
        )
    for key, role in (("accepted", backend), ("accepted2", frontend)):
        session.add(
            Notification(
                id=did("notif", key, "owner"),
                user_id=owner,
                kind="introduction_accepted",
                payload={
                    "introduction_id": str(b.intros[key].id),
                    "role_id": str(role.id),
                    "message": "A candidate said yes to an introduction",
                },
                read_at=now - timedelta(days=1),
            )
        )
    session.add(
        Notification(
            id=did("notif", "declined"),
            user_id=member,
            kind="introduction_declined",
            payload={
                "introduction_id": str(b.intros["declined"].id),
                "role_id": str(frontend.id),
                "message": "A candidate declined an introduction",
            },
        )
    )

    terms = hire_terms.get_terms()
    today = now.date()
    org_id = backend.organization_id

    async def hire(
        n: int,
        key: str,
        cand: str,
        role: Role,
        offer: date,
        start: date,
        salary: int,
        currency: str,
        paid: bool,
    ) -> None:
        fee = hire_terms.compute_fee(salary, terms.fee_rate)
        reported = offer + timedelta(days=3)
        row = Hire(
            id=did("hire", key),
            introduction_id=b.intros[key].id,
            organization_id=org_id,
            role_title=role.title,
            introduced_on=b.intros[key].introduced_at.date(),  # type: ignore[union-attr]
            offer_signed_date=offer,
            start_date=start,
            base_salary=salary,
            currency=currency,
            fee_amount=fee,
            invoice_due_date=hire_terms.invoice_due(offer, terms),
            refund_deadline=hire_terms.refund_last_leaving_day(start, terms),
            status="paid" if paid else "invoiced",
            reported_on=reported,
            reported_late=False,
            reported_by=owner,
            paid_on=reported + timedelta(days=10) if paid else None,
        )
        session.add(row)
        await session.flush()
        seq = INVOICE_SEQ_START + n
        inv = HireInvoice(
            id=did("invoice", key),
            hire_id=row.id,
            organization_id=org_id,
            year=reported.year,
            seq=seq,
            number=f"{terms.invoice_prefix}-{reported.year}-{seq:04d}",
            issued_on=reported,
            due_on=hire_terms.invoice_due(offer, terms),
            amount=fee,
            currency=currency,
        )
        session.add(inv)
        await session.flush()
        session.add(
            HireLedgerEntry(
                id=did("ledger", key, "fee"),
                organization_id=org_id,
                hire_id=row.id,
                kind="fee_raised",
                amount=fee,
                currency=currency,
                occurred_on=reported,
                note=f"Invoice {inv.number}",
            )
        )
        if paid:
            session.add(
                HireLedgerEntry(
                    id=did("ledger", key, "paid"),
                    organization_id=org_id,
                    hire_id=row.id,
                    kind="paid",
                    amount=fee,
                    currency=currency,
                    occurred_on=reported + timedelta(days=10),
                    note="Paid (demo)",
                )
            )

    # Dev: hired long ago and paid; the refund window is over.
    await hire(
        0,
        "accepted",
        "dev",
        backend,
        today - timedelta(days=190),
        today - timedelta(days=160),
        160000,
        "USD",
        paid=True,
    )
    # Elena: started two weeks ago; invoiced and inside the refund window.
    await hire(
        1,
        "accepted2",
        "elena",
        frontend,
        today - timedelta(days=30),
        today - timedelta(days=14),
        80000,
        "EUR",
        paid=False,
    )
    await session.flush()


async def _candidate_side(
    session: AsyncSession, world: dict[str, Any], b: Built, now: datetime
) -> None:
    asha = b.profiles["asha"]
    user = b.users["asha"]
    # A chat, with what the agent learned.
    conv = Conversation(
        id=did("conv", "asha"),
        user_id=user.id,
        side="candidate",
        subject_kind="profile",
        subject_id=asha.id,
        title="Looking for a payments backend role",
    )
    session.add(conv)
    await session.flush()
    first_user_msg = None
    for n, msg in enumerate(world["chat"]):
        row = Message(
            id=did("msg", "asha", str(n)),
            conversation_id=conv.id,
            role=msg["role"],
            content=msg["content"],
        )
        row.created_at = now - timedelta(hours=5) + timedelta(minutes=n)
        session.add(row)
        await session.flush()
        if n == 2:
            first_user_msg = row
    session.add(
        MemoryEvent(
            id=did("memory", "asha"),
            conversation_id=conv.id,
            message_id=first_user_msg.id if first_user_msg else None,
            learned="Nothing under 45 lakh base.",
            created_preference_ids=[b.preferences["asha"][2].id],
            closed_preference_ids=[],
        )
    )
    # A tailored resume in each state.
    base = did("resume", "asha")
    for state, job in (
        ("draft", "tally_backend"),
        ("approved", "orbit_pipelines"),
        ("rejected", "tally_data"),
    ):
        session.add(
            TailoredResume(
                id=did("tailored", state),
                profile_id=asha.id,
                job_id=b.jobs[job].id,
                base_resume_id=base,
                status=state,
                draft_status="done",
                decided_at=None if state == "draft" else now - timedelta(days=1),
                prompt_version="demo",
                edits=[
                    {
                        "section": "summary",
                        "experience_index": None,
                        "bullet_index": None,
                        "before": world["candidates"][0]["summary"],
                        "after": "Backend engineer with eight years in payments and data pipelines, in Python and Go.",
                        "reason": "Leads with payments, which this job is about.",
                        "accepted": None if state == "draft" else state == "approved",
                    },
                    {
                        "section": "experience",
                        "experience_index": 0,
                        "bullet_index": 0,
                        "before": world["candidates"][0]["experience"][0]["bullets"][0],
                        "after": "Moved the payments ledger to event sourcing, cutting reconciliation from hours to minutes.",
                        "reason": "Names the ledger work the job asks for.",
                        "accepted": None if state == "draft" else state == "approved",
                    },
                ],
            )
        )
    await session.flush()
    # The morning digest and its notification.
    digest_matches = [
        b.matches[("asha", str(b.jobs[k].id))].id for k in ("tally_backend", "orbit_pipelines")
    ]
    digest = Digest(
        id=did("digest", "asha"),
        profile_id=asha.id,
        digest_date=now.date(),
        match_ids=digest_matches,
        status="sent",
        sent_at=now - timedelta(hours=2),
    )
    session.add(digest)
    session.add(
        Notification(
            id=did("notif", "digest", "asha"),
            user_id=user.id,
            kind="digest",
            payload={
                "digest_id": str(digest.id),
                "date": now.date().isoformat(),
                "count": 2,
                "message": "2 new matches today",
                "matches": [
                    {
                        "match_id": str(b.matches[("asha", str(b.jobs[k].id))].id),
                        "job_id": str(b.jobs[k].id),
                        "title": b.jobs[k].title,
                        "company": next(
                            c["name"]
                            for c in world["public_companies"]
                            if did("company", c["key"]) == b.jobs[k].company_id
                        ),
                        "label": b.matches[("asha", str(b.jobs[k].id))].label,
                        "headline_reason": b.matches[("asha", str(b.jobs[k].id))].headline_reason,
                    }
                    for k in ("tally_backend", "orbit_pipelines")
                ],
            },
        )
    )
    # An application to a hosted role, with the person's primary resume.
    role = b.roles["r_design"]
    session.add(
        RoleApplication(
            id=did("role_app", "ben"),
            role_id=role.id,
            organization_id=role.organization_id,
            job_id=role.job_id,
            profile_id=b.profiles["ben"].id,
            made_introduction=False,
            state="submitted",
            review_status="reviewing",
            resume_source="primary",
            file_key=f"resumes/{b.profiles['ben'].id}/{did('resume', 'ben')}.pdf",
            file_name="Ben_Okafor_resume.pdf",
            content_type="application/pdf",
            consent_text="I agree to share my profile and resume with Northwind Labs (demo) for this role.",
            submitted_at=now - timedelta(days=2),
            opened_at=now - timedelta(days=1),
            opened_by=b.users["nw_member"].id,
            review_status_at=now - timedelta(days=1),
            review_status_by=b.users["nw_member"].id,
        )
    )
    session.add(
        Application(
            id=did("application", "ben"),
            profile_id=b.profiles["ben"].id,
            job_id=role.job_id,
            channel="hosted",
            status="submitted",
            submitted_at=now - timedelta(days=2),
        )
    )
    await session.flush()


async def build(session: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """Reset the demo world, then write it again. Same ids, same rows, every time."""
    now = (now or datetime.now(UTC)).replace(microsecond=0)
    await reset(session)
    world = load_world()
    b = Built()
    await _people(session, world, b, now)
    await _jobs_and_matches(session, world, b, now)
    await _companies(session, world, b, now)
    await _explanations(session, world, b)
    await _intros_and_hires(session, b, now)
    await _candidate_side(session, world, b, now)
    await session.flush()
    return await remaining(session)


def sign_in_table(settings_web: str) -> str:
    world = load_world()
    rows = [
        ("admin", email("admin"), "Admin: approves companies, marks invoices paid"),
        (
            "company owner",
            email("nw_owner"),
            "Northwind Labs (approved): 3 open roles, 1 paused, 1 draft, 2 hires",
        ),
        ("company member", email("nw_member"), "Northwind Labs member: shortlists, introductions"),
        ("pending company", email("bb_owner"), "Bluebird Health: waiting for admin approval"),
    ]
    notes = {
        "asha": "matches kept and set aside, chat, digest, 3 tailored resumes, an intro request",
        "ben": "applied to the hosted Product Designer role",
        "chloe": "declined an introduction",
        "dev": "accepted an introduction; hired (paid)",
        "elena": "accepted an introduction; hired (inside the refund window)",
        "farid": "introduction request expired",
    }
    for c in world["candidates"]:
        rows.append((f"candidate {c['name'].split()[0]}", email(c["key"]), notes.get(c["key"], "")))
    width = max(len(r[1]) for r in rows)
    lines = [
        f"Sign in at {settings_web}/sign-in with any of these. The code is in the API log (the 'email (console)' line), unless real email is set up in .env.",
        "",
    ]
    lines.append(f"  {'who':<18} {'email':<{width}}  what to look at")
    for who, mail, what in rows:
        lines.append(f"  {who:<18} {mail:<{width}}  {what}")
    return "\n".join(lines)


async def _main(command: str) -> int:
    settings = get_settings()
    try:
        async with session_scope() as session:
            if command == "build":
                counts = await build(session)
            elif command == "reset":
                deleted = await reset(session)
                counts = await remaining(session)
                print(
                    "Deleted:",
                    ", ".join(f"{k} {v}" for k, v in sorted(deleted.items())) or "nothing",
                )
            else:
                counts = await remaining(session)
        if command == "build":
            from app.core.auth_config import get_auth_settings

            print(f"Demo world ready in database {settings.database_name}.")
            print(", ".join(f"{k} {v}" for k, v in counts.items()))
            print()
            print(sign_in_table(get_auth_settings().web_origin))
        else:
            print(
                f"Demo rows left in {settings.database_name}:",
                ", ".join(f"{k} {v}" for k, v in counts.items()),
            )
    finally:
        await dispose_engine()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts.demo", description=__doc__)
    parser.add_argument("command", choices=["build", "reset", "check"])
    args = parser.parse_args(argv)
    return asyncio.run(_main(args.command))


if __name__ == "__main__":
    sys.exit(main())
