"""Export and delete of a person's account (P2-S5)."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.company.models import CompanyConversation  # P3-S6
from app.agent.models import Conversation, MemoryEvent, Message
from app.companies.applications.models import (  # P3-S4
    RoleApplication,
)
from app.companies.explain.models import CompanyExplanationRow  # P3-S6
from app.companies.hires.models import PriorContactClaim
from app.companies.models import (
    Hire,
    Introduction,
    Organization,
    OrgMember,
    Role,
    Shortlist,
    ShortlistFeedback,
)
from app.core.account import DELETED_ACTION, EXPORT_CATEGORIES, build_export, delete_account
from app.core.audit_models import AuditLog
from app.core.auth_models import AuthIdentity, OtpCode, Session, User
from app.core.config import get_settings
from app.core.files import get_file_store
from app.delivery.digest.models import DigestSettings
from app.delivery.models import Application, Digest, Notification, TailoredResume
from app.jobs.models import Job
from app.matching.models import Match, MatchFeedback, MatchHistory, MatchRun, TrackedApplication
from app.people.models import (
    EmployerBlock,
    Preference,
    Profile,
    ProfileEducation,
    ProfileExperience,
    ProfileSkill,
    Resume,
)


@dataclass
class Person:
    user_id: uuid.UUID
    profile_id: uuid.UUID
    email: str
    match_id: uuid.UUID
    file_keys: list[str]


@pytest.fixture
async def seeded(db: AsyncSession) -> AsyncSession:
    from scripts.seed import seed

    await seed()
    return db


async def make_full_person(db: AsyncSession, email: str) -> Person:
    """A person with a row in every table that can hold their data, and two files."""
    now = datetime.now(UTC)
    user = User(email=email, name="Full Person")
    db.add(user)
    await db.flush()
    db.add(AuthIdentity(user_id=user.id, provider="email_otp", subject=email))
    db.add(
        Session(user_id=user.id, token_hash=uuid.uuid4().hex, expires_at=now + timedelta(days=1))
    )
    db.add(OtpCode(email=email, code_hash="x" * 64, expires_at=now))
    profile = Profile(user_id=user.id, full_name="Full Person", contact_email=email, country="IN")
    db.add(profile)
    await db.flush()
    pid = profile.id
    db.add(ProfileExperience(profile_id=pid, company="Acme", title="Engineer"))
    db.add(ProfileEducation(profile_id=pid, institution="IIT"))
    db.add(ProfileSkill(profile_id=pid, name="Go", normalized_name="go"))

    store = get_file_store()
    resume_key = f"resumes/{pid}/cv.pdf"
    tailored_key = f"tailored-resumes/{pid}/cv-acme.pdf"
    await store.put(resume_key, b"%PDF resume")
    await store.put(tailored_key, b"%PDF tailored")
    resume = Resume(
        profile_id=pid, file_key=resume_key, parsed_text="Full Person, engineer at Acme"
    )
    db.add(resume)
    old = Preference(
        profile_id=pid,
        kind="dealbreaker",
        dimension="industry",
        operator="not_in",
        value=["fintech"],
        statement="No banks",
        active=False,
        closed_at=now,
    )
    db.add(old)
    await db.flush()
    new = Preference(
        profile_id=pid,
        kind="dealbreaker",
        dimension="industry",
        operator="not_in",
        value=["fintech"],
        statement="No fintech",
    )
    db.add(new)
    await db.flush()
    old.superseded_by = new.id
    db.add(EmployerBlock(profile_id=pid, company_domain="acme.com"))
    db.add(DigestSettings(profile_id=pid, next_due_at=now))

    job_id = await db.scalar(select(Job.id).order_by(Job.id).limit(1))
    assert job_id is not None
    run = MatchRun(subject_kind="profile", subject_id=pid, trigger="on_demand")
    db.add(run)
    await db.flush()
    match = Match(
        profile_id=pid,
        job_id=job_id,
        run_id=run.id,
        status="kept",
        label="fit",
        score=0.9,
        headline_reason="Strong Go background",
        reasons=["Go"],
        gaps=["No Rust"],
        to_check=["Visa"],
    )
    db.add(match)
    await db.flush()
    db.add(MatchHistory(match_id=match.id, run_id=run.id, version=1, status="kept", data={}))
    db.add(MatchFeedback(match_id=match.id, actor_id=user.id, action="saved"))
    db.add(
        TrackedApplication(
            user_id=user.id,
            company="Pixelcraft",
            role="Designer",
            stage="applied",
            stage_at=datetime.now(UTC),
        )
    )

    conv = Conversation(user_id=user.id, side="candidate", subject_kind="profile", subject_id=pid)
    db.add(conv)
    await db.flush()
    msg = Message(conversation_id=conv.id, role="user", content="I want remote work")
    db.add(msg)
    await db.flush()
    db.add(MemoryEvent(conversation_id=conv.id, message_id=msg.id, learned="wants remote"))

    digest = Digest(profile_id=pid, digest_date=date.today(), match_ids=[match.id], status="sent")
    db.add(digest)
    await db.flush()
    db.add(Notification(user_id=user.id, kind="digest", payload={"digest_id": str(digest.id)}))
    tailored = TailoredResume(
        profile_id=pid, job_id=job_id, base_resume_id=resume.id, edits=[], file_key=tailored_key
    )
    db.add(tailored)
    await db.flush()
    db.add(Application(profile_id=pid, job_id=job_id, channel="external"))

    org = Organization(name=f"Org {email}", domain=f"{uuid.uuid4().hex[:8]}.example.com")
    db.add(org)
    await db.flush()
    db.add(OrgMember(organization_id=org.id, user_id=user.id))
    role = Role(organization_id=org.id, raw_description="Backend role")
    db.add(role)
    await db.flush()
    db.add(Shortlist(role_id=role.id, entries=[match.id]))
    db.add(  # P3-S2
        ShortlistFeedback(
            role_id=role.id, profile_id=pid, match_id=match.id, created_by=user.id,
            verdict="interested",
        )
    )  # fmt: skip
    db.add(  # P3-S6
        CompanyExplanationRow(
            role_id=role.id, profile_id=pid, match_id=match.id, person_version="v",
            role_hash="r", explanation={"headline": "Fits"},
        )
    )  # fmt: skip
    company_conv = Conversation(user_id=user.id, side="company")  # P3-S6
    db.add(company_conv)
    await db.flush()
    db.add(CompanyConversation(conversation_id=company_conv.id, organization_id=org.id))
    intro = Introduction(role_id=role.id, profile_id=pid, match_id=match.id)
    db.add(intro)
    await db.flush()
    db.add(Hire(introduction_id=intro.id, base_salary=100, currency="USD", fee_amount=10))
    db.add(  # P3-S4
        RoleApplication(
            role_id=role.id, organization_id=org.id, job_id=job_id, profile_id=pid,
            introduction_id=intro.id, state="submitted", resume_source="primary",
            consent_text="ok", submitted_at=datetime.now(UTC), opened_by=user.id,
        )
    )  # fmt: skip
    db.add(  # P3-S5
        PriorContactClaim(
            introduction_id=intro.id,
            organization_id=org.id,
            kind="applied",
            contact_on=date(2026, 1, 1),
            evidence_text="Applied in January",
            status="pending",
            filed_on=date(2026, 1, 2),
        )
    )
    db.add(
        AuditLog(
            actor_id=user.id,
            action="preference.closed",
            entity_type="preferences",
            entity_id=old.id,
            before={"statement": "No banks"},
        )
    )
    await db.commit()
    from app.core.quotas import UsageEvent  # L3

    db.add(UsageEvent(action="chat_turn", user_id=user.id))
    await db.commit()
    return Person(user.id, pid, email, match.id, [resume_key, tailored_key])


async def user_rows(db: AsyncSession, p: Person) -> dict[str, int]:
    """Rows that hold this person's data, per table. Every table that can hold it."""
    uid, pid, email = str(p.user_id), str(p.profile_id), p.email
    queries = {
        "users": "SELECT count(*) FROM users WHERE id = :u OR lower(email) = lower(:e)",
        "auth_identities": "SELECT count(*) FROM auth_identities WHERE user_id = :u",
        "sessions": "SELECT count(*) FROM sessions WHERE user_id = :u",
        "otp_codes": "SELECT count(*) FROM otp_codes WHERE lower(email) = lower(:e)",
        "profiles": "SELECT count(*) FROM profiles WHERE id = :p OR user_id = :u",
        "profile_experiences": "SELECT count(*) FROM profile_experiences WHERE profile_id = :p",
        "profile_education": "SELECT count(*) FROM profile_education WHERE profile_id = :p",
        "profile_skills": "SELECT count(*) FROM profile_skills WHERE profile_id = :p",
        "resumes": "SELECT count(*) FROM resumes WHERE profile_id = :p",
        "preferences": "SELECT count(*) FROM preferences WHERE profile_id = :p",
        "employer_blocks": "SELECT count(*) FROM employer_blocks WHERE profile_id = :p",
        "digest_settings": "SELECT count(*) FROM digest_settings WHERE profile_id = :p",
        "match_runs": "SELECT count(*) FROM match_runs WHERE subject_id = :p",
        "matches": "SELECT count(*) FROM matches WHERE profile_id = :p",
        "match_history": "SELECT count(*) FROM match_history WHERE match_id = :m",
        "match_feedback": "SELECT count(*) FROM match_feedback WHERE match_id = :m OR actor_id = :u",
        "tracked_applications": "SELECT count(*) FROM tracked_applications WHERE user_id = :u",
        "conversations": "SELECT count(*) FROM conversations WHERE user_id = :u OR subject_id = :p",
        "messages": "SELECT count(*) FROM messages m JOIN conversations c"
        " ON c.id = m.conversation_id WHERE c.user_id = :u",
        "memory_events": "SELECT count(*) FROM memory_events e JOIN conversations c"
        " ON c.id = e.conversation_id WHERE c.user_id = :u",
        "digests": "SELECT count(*) FROM digests WHERE profile_id = :p OR :m = ANY(match_ids)",
        "notifications": "SELECT count(*) FROM notifications WHERE user_id = :u",
        "tailored_resumes": "SELECT count(*) FROM tailored_resumes WHERE profile_id = :p",
        "applications": "SELECT count(*) FROM applications WHERE profile_id = :p",
        "org_members": "SELECT count(*) FROM org_members WHERE user_id = :u",
        "introductions": "SELECT count(*) FROM introductions WHERE profile_id = :p OR match_id = :m",
        # B39 (P3-S5): a hire survives deletion, unlinked and anonymised.
        "hires": "SELECT count(*) FROM hires h LEFT JOIN introductions i"
        " ON i.id = h.introduction_id WHERE i.profile_id = :p"
        " OR (h.introduction_id IS NULL AND h.anonymised_at IS NULL)",
        "prior_contact_claims": "SELECT count(*) FROM prior_contact_claims c"
        " JOIN introductions i ON i.id = c.introduction_id WHERE i.profile_id = :p",
        "shortlists": "SELECT count(*) FROM shortlists WHERE :m = ANY(entries)",
        "shortlist_feedback": "SELECT count(*) FROM shortlist_feedback"
        " WHERE profile_id = :p OR created_by = :u",
        "role_applications": "SELECT count(*) FROM role_applications"  # P3-S4
        " WHERE profile_id = :p OR opened_by = :u",
        "company_explanations": "SELECT count(*) FROM company_explanations"  # P3-S6
        " WHERE profile_id = :p",
        "company_conversations": "SELECT count(*) FROM company_conversations x"  # P3-S6
        " JOIN conversations c ON c.id = x.conversation_id WHERE c.user_id = :u",
        "usage_events": "SELECT count(*) FROM usage_events WHERE user_id = :u",  # L3
        "audit_log": "SELECT count(*) FROM audit_log WHERE actor_id = :u OR entity_id = :u"
        " OR entity_id = :p OR before::text LIKE '%' || :e || '%'"
        " OR after::text LIKE '%' || :e || '%' OR after::text LIKE '%' || :u || '%'",
    }
    params = {"u": uid, "p": pid, "e": email, "m": str(p.match_id)}
    out = {}
    for table, sql in queries.items():
        out[table] = int(await db.scalar(text(sql), params) or 0)
    return out


def _file_path(key: str) -> Path:
    return get_settings().file_store_dir / key


def _headers(email: str) -> dict[str, str]:
    return {"X-Dev-User": email}


# Tables linked to a person with no foreign key: they are checked by value.
LINKED_WITHOUT_FOREIGN_KEY = {"users", "otp_codes", "match_runs", "audit_log"}
# Tables with a foreign key path to a person that hold no data about them.
NOT_PERSONAL = {
    # P3-S5: the organization's books; they point at a hire, which is anonymised (B39).
    "hire_invoices": "an invoice: organization, number, dates and amount",
    "hire_ledger": "money events of the organization; append-only, no person data",
    "hire_refund_requests": "a leaving reason and date on an anonymised hire",
    "roles": "a company's role; created_by is set to null when its author leaves",
    # L3: an action name and ids for the daily paid-action limits; cascades with the user.
    "usage_events": "paid-action counts (ids only); deleted with the user by cascade",
}


def tables_linked_to_a_person() -> set[str]:
    """Every table with a foreign-key path to ``users`` or ``profiles``, plus the
    ones linked by value. Read from the models, so a new table is seen at once."""
    import app.models  # noqa: F401  (every model registered)
    from app.core.db import Base

    linked = {"users", "profiles"}
    changed = True
    while changed:
        changed = False
        for table in Base.metadata.sorted_tables:
            if table.name in linked:
                continue
            if any(fk.column.table.name in linked for fk in table.foreign_keys):
                linked.add(table.name)
                changed = True
    return (linked | LINKED_WITHOUT_FOREIGN_KEY) - set(NOT_PERSONAL)


async def test_every_table_with_a_user_link_is_built_exported_and_deleted(db: AsyncSession) -> None:
    """A new table that can hold a person's data must be added to make_full_person
    (so it gets a row), to user_rows (so deletion is checked) and to a module's
    export_for_user / delete_for_user. This fails until all three are done."""
    p = Person(uuid.uuid4(), uuid.uuid4(), "nobody@example.com", uuid.uuid4(), [])
    covered = set((await user_rows(db, p)).keys())
    missing = tables_linked_to_a_person() - covered
    assert missing == set(), f"tables with person data not covered: {sorted(missing)}"


async def test_export_holds_every_row_built_for_the_person(seeded: AsyncSession) -> None:
    """Every row make_full_person wrote is in the export, table by table. Sign-in
    codes, the audit trail and company shortlists are the system's or the
    company's and are not exported (deletion still covers them)."""
    not_exported = {"otp_codes", "audit_log", "shortlists"}
    p = await make_full_person(seeded, "every.row@example.com")
    dump = json.dumps(await build_export(seeded, p.user_id))
    ids = await user_rows_ids(seeded, p)
    assert tables_linked_to_a_person() - not_exported <= set(ids), "add the table to user_rows_ids"
    missing = []
    for table, row_ids in ids.items():
        assert row_ids, f"make_full_person wrote no {table} row"
        missing += [f"{table}:{i}" for i in row_ids if i not in dump]
    assert missing == []


async def user_rows_ids(db: AsyncSession, p: Person) -> dict[str, list[str]]:
    """The ids of this person's rows per table (the same tables as user_rows)."""
    uid, pid = str(p.user_id), str(p.profile_id)
    m = str(p.match_id)
    queries = {
        "users": "SELECT id FROM users WHERE id = :u",
        "auth_identities": "SELECT id FROM auth_identities WHERE user_id = :u",
        "sessions": "SELECT id FROM sessions WHERE user_id = :u",
        "profiles": "SELECT id FROM profiles WHERE id = :p",
        "profile_experiences": "SELECT id FROM profile_experiences WHERE profile_id = :p",
        "profile_education": "SELECT id FROM profile_education WHERE profile_id = :p",
        "profile_skills": "SELECT id FROM profile_skills WHERE profile_id = :p",
        "resumes": "SELECT id FROM resumes WHERE profile_id = :p",
        "preferences": "SELECT id FROM preferences WHERE profile_id = :p",
        "employer_blocks": "SELECT id FROM employer_blocks WHERE profile_id = :p",
        "digest_settings": "SELECT id FROM digest_settings WHERE profile_id = :p",
        "match_runs": "SELECT id FROM match_runs WHERE subject_id = :p",
        "matches": "SELECT id FROM matches WHERE profile_id = :p",
        "match_history": "SELECT id FROM match_history WHERE match_id = :m",
        "match_feedback": "SELECT id FROM match_feedback WHERE match_id = :m",
        "tracked_applications": "SELECT id FROM tracked_applications WHERE user_id = :u",
        "conversations": "SELECT id FROM conversations WHERE user_id = :u",
        "messages": "SELECT m.id FROM messages m JOIN conversations c"
        " ON c.id = m.conversation_id WHERE c.user_id = :u",
        "memory_events": "SELECT e.id FROM memory_events e JOIN conversations c"
        " ON c.id = e.conversation_id WHERE c.user_id = :u",
        "digests": "SELECT id FROM digests WHERE profile_id = :p",
        "notifications": "SELECT id FROM notifications WHERE user_id = :u",
        "tailored_resumes": "SELECT id FROM tailored_resumes WHERE profile_id = :p",
        "applications": "SELECT id FROM applications WHERE profile_id = :p",
        "org_members": "SELECT id FROM org_members WHERE user_id = :u",
        "introductions": "SELECT id FROM introductions WHERE profile_id = :p",
        "shortlist_feedback": "SELECT id FROM shortlist_feedback WHERE profile_id = :p",
        "role_applications": "SELECT id FROM role_applications WHERE profile_id = :p",  # P3-S4
        "company_explanations": "SELECT id FROM company_explanations WHERE profile_id = :p",
        "company_conversations": "SELECT x.id FROM company_conversations x JOIN conversations c"
        " ON c.id = x.conversation_id WHERE c.user_id = :u",
        "hires": "SELECT h.id FROM hires h JOIN introductions i"
        " ON i.id = h.introduction_id WHERE i.profile_id = :p",
        "prior_contact_claims": "SELECT c.id FROM prior_contact_claims c JOIN introductions i"
        " ON i.id = c.introduction_id WHERE i.profile_id = :p",
    }
    params = {"u": uid, "p": pid, "m": m}
    out: dict[str, list[str]] = {}
    for table, sql in queries.items():
        out[table] = [str(r) for r in (await db.execute(text(sql), params)).scalars()]
    return out


async def test_every_table_with_person_data_is_checked(db: AsyncSession) -> None:
    """A new table with a user_id or profile_id column must be added to user_rows."""
    rows = await db.execute(
        text(
            "SELECT DISTINCT table_name FROM information_schema.columns"
            " WHERE table_schema = 'public' AND column_name IN ('user_id', 'profile_id')"
        )
    )
    tables = {r[0] for r in rows}
    p = Person(uuid.uuid4(), uuid.uuid4(), "nobody@example.com", uuid.uuid4(), [])
    covered = set((await user_rows(db, p)).keys())
    assert tables <= covered, tables - covered


async def test_export_holds_every_category(seeded: AsyncSession) -> None:
    p = await make_full_person(seeded, "full.person@example.com")
    data = await build_export(seeded, p.user_id)
    for key in EXPORT_CATEGORIES:
        assert data[key], f"{key} is empty"
    assert data["account"]["user"]["email"] == p.email
    assert data["account"]["sign_in_methods"]
    assert "token_hash" not in data["account"]["sessions"][0]
    assert data["profile"]["record"]["contact"]["full_name"] == "Full Person"
    assert data["profile"]["experiences"] and data["profile"]["skills"]
    assert data["resumes"][0]["parsed_text"].startswith("Full Person")
    statements = {r["statement"]: r["active"] for r in data["preferences"]}
    assert statements == {"No banks": False, "No fintech": True}  # with history
    match = data["matches"][0]
    assert match["headline_reason"] == "Strong Go background"
    assert match["gaps"] == ["No Rust"] and match["history"]
    assert data["feedback"][0]["action"] == "saved"
    assert data["tracked_applications"][0]["company"] == "Pixelcraft"
    assert data["conversations"][0]["messages"][0]["content"] == "I want remote work"
    assert data["conversations"][0]["memory_events"]
    assert data["digests"] and data["notifications"] and data["tailored_resumes"]
    json.dumps(data)  # plain JSON all the way down


async def test_export_api_downloads_only_your_own(
    seeded: AsyncSession, client: httpx.AsyncClient
) -> None:
    p = await make_full_person(seeded, "owner@example.com")
    other = await client.get("/api/account/export", headers=_headers("someone.else@example.com"))
    assert other.status_code == 200
    body = other.json()
    assert body["account"]["user"]["email"] == "someone.else@example.com"
    assert body["profile"] is None and body["matches"] == []
    assert "owner@example.com" not in other.text and str(p.profile_id) not in other.text

    mine = await client.get("/api/account/export", headers=_headers(p.email))
    assert mine.status_code == 200
    assert "attachment" in mine.headers["content-disposition"]
    assert mine.json()["profile"]["row"]["id"] == str(p.profile_id)


async def test_signed_out_cannot_export_or_delete(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/account/export")).status_code == 401
    assert (await client.post("/api/account/delete", json={"confirm": "x"})).status_code == 401


async def test_delete_leaves_no_row_and_no_file(seeded: AsyncSession) -> None:
    p = await make_full_person(seeded, "gone@example.com")
    keep = await make_full_person(seeded, "stays@example.com")
    before = await user_rows(seeded, p)
    assert all(n > 0 for n in before.values()), before
    for key in p.file_keys:
        assert _file_path(key).exists()

    assert await delete_account(seeded, p.user_id) is True

    after = await user_rows(seeded, p)
    assert after == dict.fromkeys(after, 0), after
    for key in p.file_keys:
        assert not _file_path(key).exists()
    # B35: the person's folders go too.
    assert not _file_path(f"resumes/{p.profile_id}").exists()
    assert not _file_path(f"tailored-resumes/{p.profile_id}").exists()
    # The other person is untouched.
    assert all(n > 0 for n in (await user_rows(seeded, keep)).values())
    for key in keep.file_keys:
        assert _file_path(key).exists()
    # One audit row says a deletion happened; it names nobody.
    audit = (await seeded.scalars(select(AuditLog).where(AuditLog.action == DELETED_ACTION))).all()
    assert len(audit) == 1
    row = audit[0]
    assert row.actor_id is None and row.entity_id is None and row.entity_key is None
    assert p.email not in json.dumps(row.after) and str(p.user_id) not in json.dumps(row.after)


async def test_deleting_twice_is_safe(seeded: AsyncSession) -> None:
    p = await make_full_person(seeded, "twice@example.com")
    assert await delete_account(seeded, p.user_id) is True
    assert await delete_account(seeded, p.user_id) is False
    count = await seeded.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.action == DELETED_ACTION)
    )
    assert count == 1


async def test_delete_api_needs_the_typed_email_and_only_deletes_you(
    seeded: AsyncSession, client: httpx.AsyncClient
) -> None:
    p = await make_full_person(seeded, "victim@example.com")
    # Someone else typing the victim's email deletes only their own account.
    wrong = await client.post(
        "/api/account/delete", json={"confirm": "nope"}, headers=_headers("attacker@example.com")
    )
    assert wrong.status_code == 400 and wrong.json()["error"]["code"] == "confirmation_mismatch"
    other = await client.post(
        "/api/account/delete",
        json={"confirm": p.email},
        headers=_headers("attacker@example.com"),
    )
    assert other.status_code == 400
    assert (await user_rows(seeded, p))["users"] == 1

    ok = await client.post(
        "/api/account/delete", json={"confirm": p.email.upper()}, headers=_headers(p.email)
    )
    assert ok.status_code == 200 and ok.json() == {"deleted": True}
    assert (await user_rows(seeded, p))["users"] == 0


async def test_delete_with_a_session_cookie_ends_it(
    seeded: AsyncSession, client: httpx.AsyncClient
) -> None:
    from app.core.auth_sessions import create_session

    p = await make_full_person(seeded, "cookie@example.com")
    user = await seeded.get(User, p.user_id)
    assert user is not None
    issued = await create_session(seeded, user, user_agent="test", ip_address=None)
    await seeded.commit()
    client.cookies.update({"elip_session": issued.token, "elip_csrf": "t"})
    resp = await client.post(
        "/api/account/delete", json={"confirm": p.email}, headers={"X-CSRF-Token": "t"}
    )
    assert resp.status_code == 200
    assert "elip_session=" in resp.headers.get("set-cookie", "")
    assert (await client.get("/api/me")).status_code == 401
    remaining = await seeded.scalar(
        select(func.count()).select_from(Session).where(Session.user_id == p.user_id)
    )
    assert remaining == 0
