"""Roles: create from text, edit, publish as a hosted job, shortlist, privacy, feedback."""

from __future__ import annotations

import json
import re
import uuid

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.companies.models import Role, Shortlist, ShortlistFeedback
from app.companies.roles import intake
from app.contracts import MatchTrigger, ProfileVisibility
from app.core.auth_models import User
from app.jobs.models import Job
from app.people import service as people_service
from app.people.models import Profile
from tests.companies.roles.conftest import BACKEND_ROLE, INTAKE_REPLY, Org, drain, make_org
from tests.matching.conftest import profile_id_for

ASHA = "asha.rao@example.com"
BASE = "/api/companies/roles"


async def _published(client: httpx.AsyncClient, org: Org) -> dict:
    made = await client.post(BASE, json={"description": BACKEND_ROLE}, headers=org.headers)
    assert made.status_code == 201, made.text
    role = made.json()
    pub = await client.post(f"{BASE}/{role['id']}/publish", headers=org.headers)
    assert pub.status_code == 200, pub.text
    await drain()
    return pub.json()


async def _shortlist(client: httpx.AsyncClient, org: Org, role_id: str) -> dict:
    got = await client.get(f"{BASE}/{role_id}/shortlist", headers=org.headers)
    assert got.status_code == 200, got.text
    return got.json()


async def test_create_edit_and_list_a_draft(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    made = await client.post(BASE, json={"description": BACKEND_ROLE}, headers=org.headers)
    assert made.status_code == 201, made.text
    role = made.json()
    assert role["status"] == "draft" and role["job_id"] is None
    assert role["description"] == BACKEND_ROLE.strip()
    assert role["fields"]["salary_currency"] == "INR"

    fields = {**role["fields"], "title": "Staff Backend Engineer", "seniority": "staff"}
    edited = await client.patch(
        f"{BASE}/{role['id']}", json={"fields": fields}, headers=org.headers
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["fields"]["title"] == "Staff Backend Engineer"

    listed = await client.get(BASE, headers=org.headers)
    assert [r["id"] for r in listed.json()["items"]] == [role["id"]]
    # Nothing is matched before publishing.
    empty = await _shortlist(client, org, role["id"])
    assert empty["status"] == "none" and empty["entries"] == []


async def test_create_with_fields_keeps_them_as_given(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    """The guided setup sends the answers; nothing is read out of the description."""
    fields = {
        "title": "Platform Engineer",
        "seniority": "senior",
        "work_mode": "remote",
        "employment_type": "full_time",
        "locations": ["India"],
        "country_codes": ["IN"],
        "salary_min": 2_000_000,
        "salary_max": 3_500_000,
        "salary_currency": "INR",
        "skills": ["Go", "Kubernetes"],
        "summary": "Owns the deploy pipeline.",
    }
    made = await client.post(
        BASE,
        json={"description": "Platform Engineer. Owns the deploy pipeline.", "fields": fields},
        headers=org.headers,
    )
    assert made.status_code == 201, made.text
    got = made.json()["fields"]
    assert {k: got[k] for k in fields} == fields
    assert got["role_type"] is None and got["industry"] is None


async def test_publish_makes_a_hosted_job_and_a_shortlist(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    role = await _published(client, org)
    assert role["status"] == "open" and role["job_id"]
    job = await seeded.get(Job, uuid.UUID(role["job_id"]))
    assert job is not None and job.origin == "hosted" and job.closed_at is None
    assert job.embedding is not None and job.source_id is None

    body = await _shortlist(client, org, role["id"])
    assert body["status"] == "done"
    assert 0 < len(body["entries"]) <= 10
    entry = body["entries"][0]
    assert entry["label"] == "fit" and entry["appeal"]
    assert set(entry["profile"]) >= {"id", "headline", "experiences", "skills"}
    assert "contact" not in entry["profile"] and "email" not in entry["profile"]
    row = await seeded.scalar(select(Shortlist).where(Shortlist.role_id == uuid.UUID(role["id"])))
    assert row is not None and row.duration_ms is not None and row.counts


async def test_editing_a_published_role_updates_the_job_and_refreshes(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    role = await _published(client, org)
    job_id = uuid.UUID(role["job_id"])
    before = (await seeded.get(Job, job_id)).content_hash  # type: ignore[union-attr]
    seeded.expire_all()
    fields = {**role["fields"], "skills": ["Rust", "PostgreSQL"]}
    edited = await client.patch(
        f"{BASE}/{role['id']}", json={"fields": fields}, headers=org.headers
    )
    assert edited.status_code == 200, edited.text
    seeded.expire_all()
    job = await seeded.get(Job, job_id)
    assert job is not None and job.content_hash != before and job.skills == ["Rust", "PostgreSQL"]
    count = await seeded.scalar(
        select(func.count())
        .select_from(Shortlist)
        .where(Shortlist.role_id == uuid.UUID(role["id"]))
    )
    assert count == 2  # publish, then the edit


async def test_refresh_pause_and_close(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    role = await _published(client, org)
    refreshed = await client.post(f"{BASE}/{role['id']}/shortlist/refresh", headers=org.headers)
    assert refreshed.status_code == 202
    await drain()
    assert (await _shortlist(client, org, role["id"]))["shortlist_id"] == refreshed.json()[
        "shortlist_id"
    ]

    paused = await client.post(f"{BASE}/{role['id']}/pause", headers=org.headers)
    assert paused.json()["status"] == "paused"
    seeded.expire_all()
    job = await seeded.get(Job, uuid.UUID(role["job_id"]))
    assert job is not None and job.closed_at is not None
    no = await client.post(f"{BASE}/{role['id']}/shortlist/refresh", headers=org.headers)
    assert no.status_code == 409

    again = await client.post(f"{BASE}/{role['id']}/publish", headers=org.headers)
    assert again.json()["status"] == "open"
    seeded.expire_all()
    assert (await seeded.get(Job, uuid.UUID(role["job_id"]))).closed_at is None  # type: ignore[union-attr]

    closed = await client.post(f"{BASE}/{role['id']}/close", headers=org.headers)
    assert closed.json()["status"] == "closed"
    seeded.expire_all()
    assert (await seeded.get(Job, uuid.UUID(role["job_id"]))).closed_at is not None  # type: ignore[union-attr]
    assert (
        await client.post(f"{BASE}/{role['id']}/publish", headers=org.headers)
    ).status_code == 409


async def test_another_organization_gets_404_and_pending_gets_403(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    role = await _published(client, org)
    other = await make_org(seeded, "Other Co", "other.example", "boss@other.example")
    for method, path in [
        ("GET", f"{BASE}/{role['id']}"),
        ("PATCH", f"{BASE}/{role['id']}"),
        ("POST", f"{BASE}/{role['id']}/publish"),
        ("POST", f"{BASE}/{role['id']}/pause"),
        ("POST", f"{BASE}/{role['id']}/close"),
        ("GET", f"{BASE}/{role['id']}/shortlist"),
        ("POST", f"{BASE}/{role['id']}/shortlist/refresh"),
    ]:
        kwargs = {"json": {"description": BACKEND_ROLE}} if method == "PATCH" else {}
        got = await client.request(method, path, headers=other.headers, **kwargs)
        assert got.status_code == 404, (method, path, got.status_code)
    listed = await client.get(BASE, headers=other.headers)
    assert listed.json()["items"] == []
    stranger = await client.get(BASE, headers={"X-Dev-User": "nobody@else.example"})
    assert stranger.status_code == 404
    pending = await make_org(seeded, "Wait Co", "wait.example", "w@wait.example", "pending")
    got = await client.post(BASE, json={"description": BACKEND_ROLE}, headers=pending.headers)
    assert got.status_code == 403 and got.json()["error"]["code"] == "organization_pending"
    admin = {"X-Dev-User": "admin@elip.example", "X-Dev-Role": "admin"}
    assert (await client.get(f"{BASE}/{role['id']}", headers=admin)).status_code == 200


def _remote_anywhere() -> None:
    """A remote role open to every country, so most people can be kept."""
    reply = {**INTAKE_REPLY, "work_mode": "remote", "locations": [], "country_codes": []}
    llm.fake_llm.on_structured(intake.PURPOSE, reply)


async def test_hidden_blocked_and_deleted_people_disappear_at_read_time(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    _remote_anywhere()
    role = await _published(client, org)
    first = await _shortlist(client, org, role["id"])
    ids = [e["profile"]["id"] for e in first["entries"]]
    assert len(ids) >= 3, ids
    hidden, blocked, deleted = (uuid.UUID(i) for i in ids[:3])

    await people_service.set_visibility(seeded, hidden, ProfileVisibility.HIDDEN)
    await people_service.add_block(seeded, blocked, "juniperpay.example")
    await seeded.commit()
    profile = await seeded.get(Profile, deleted)
    assert profile is not None
    user = await seeded.get(User, profile.user_id)
    assert user is not None
    gone = await client.post(
        "/api/account/delete", json={"confirm": user.email}, headers={"X-Dev-User": user.email}
    )
    assert gone.status_code in (200, 204), gone.text

    after = await _shortlist(client, org, role["id"])
    left = [e["profile"]["id"] for e in after["entries"]]
    assert set(left) == set(ids) - {str(hidden), str(blocked), str(deleted)}


async def test_people_who_work_at_the_organization_never_appear(
    seeded: AsyncSession, client: httpx.AsyncClient
) -> None:
    asha = await profile_id_for(seeded, ASHA)
    profile = await seeded.get(Profile, asha)
    assert profile is not None
    employer = profile.current_company or "Northwind Payments"
    org = await make_org(seeded, employer, "northwind.example", "hr@northwind.example")
    # A member's own profile is never shown either.
    wei = await profile_id_for(seeded, "wei.tan@example.com")
    wei_profile = await seeded.get(Profile, wei)
    assert wei_profile is not None
    from app.companies.models import OrgMember

    seeded.add(OrgMember(organization_id=org.id, user_id=wei_profile.user_id))
    await seeded.commit()
    _remote_anywhere()
    role = await _published(client, org)
    shown = {e["profile"]["id"] for e in (await _shortlist(client, org, role["id"]))["entries"]}
    assert shown and str(asha) not in shown and str(wei) not in shown


EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"\+?\d[\d\s().-]{8,}\d")
LINK = re.compile(r"(?i)https?://|www\.|linkedin\.com|github\.com|\.pdf\b|\.docx\b|resumes/")


async def test_no_shortlist_response_has_contact_details(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    # Put contact details where people do write them: the summary and a bullet.
    pid = await profile_id_for(seeded, ASHA)
    profile = await seeded.get(Profile, pid)
    assert profile is not None
    profile.summary = (
        f"{profile.summary} Reach me at asha.rao@example.com, +91 98765 43210 "
        "or https://asha.example.dev and linkedin.com/in/asha"
    )
    await seeded.commit()
    role = await _published(client, org)
    got = await client.get(f"{BASE}/{role['id']}/shortlist", headers=org.headers)
    body = got.json()
    assert any(e["profile"]["id"] == str(pid) for e in body["entries"])
    raw = got.text
    for entry in body["entries"]:
        for key in ("profile_id", "match_id"):
            entry.pop(key, None)
    text = json.dumps(body)
    text = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<id>", text)
    text = re.sub(r"\d{4}-\d{2}-\d{2}(T[\d:.+]+Z?)?", "<date>", text)
    assert not EMAIL.search(text), EMAIL.search(text)
    assert not PHONE.search(text), PHONE.search(text)
    assert not LINK.search(text), LINK.search(text)
    assert "[removed]" in raw


async def test_feedback_is_stored_for_the_company_only(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    role = await _published(client, org)
    entry = (await _shortlist(client, org, role["id"]))["entries"][0]
    pid = entry["profile"]["id"]
    url = f"{BASE}/{role['id']}/shortlist/{pid}/feedback"
    sent = await client.post(
        url, json={"verdict": "not_a_fit", "reason": "Too little Go"}, headers=org.headers
    )
    assert sent.status_code == 200, sent.text
    again = await client.post(url, json={"verdict": "interested"}, headers=org.headers)
    assert again.json()["verdict"] == "interested"
    rows = (await seeded.scalars(select(ShortlistFeedback))).all()
    assert len(rows) == 1 and rows[0].verdict == "interested" and rows[0].reason is None
    shown = (await _shortlist(client, org, role["id"]))["entries"]
    assert next(e for e in shown if e["profile"]["id"] == pid)["feedback"] == "interested"

    unknown = await client.post(
        f"{BASE}/{role['id']}/shortlist/{uuid.uuid4()}/feedback",
        json={"verdict": "interested"},
        headers=org.headers,
    )
    assert unknown.status_code == 404
    other = await make_org(seeded, "Other Co", "other.example", "boss@other.example")
    assert (
        await client.post(url, json={"verdict": "interested"}, headers=other.headers)
    ).status_code == 404

    # The candidate never sees it: not in their matches.
    person = await seeded.get(Profile, uuid.UUID(pid))
    assert person is not None
    owner = await seeded.get(User, person.user_id)
    assert owner is not None
    mine = await client.get(
        f"/api/matching/profiles/{pid}/matches", params={"limit": 200},
        headers={"X-Dev-User": owner.email},
    )  # fmt: skip
    assert "interested" not in mine.text and "not_a_fit" not in mine.text


async def test_a_hosted_job_reaches_candidates_with_no_engine_change(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    from app.matching import service as matching_service

    role = await _published(client, org)
    job_id = uuid.UUID(role["job_id"])
    shortlist = (await _shortlist(client, org, role["id"]))["entries"]
    pid = uuid.UUID(shortlist[0]["profile"]["id"])
    result = await matching_service.run_for_profile(seeded, pid, MatchTrigger.ON_DEMAND)
    await seeded.commit()
    found = await matching_service.find_match(seeded, pid, job_id)
    assert result.counts.retrieved > 0
    assert found is not None  # the profile run sees the hosted job like any other
    from app.jobs import service as jobs_service

    assert (await jobs_service.get(seeded, job_id)).origin.value == "hosted"


async def test_export_and_delete_cover_feedback(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    from app.companies import service as companies_service

    role = await _published(client, org)
    pid = (await _shortlist(client, org, role["id"]))["entries"][0]["profile"]["id"]
    await client.post(
        f"{BASE}/{role['id']}/shortlist/{pid}/feedback",
        json={"verdict": "not_a_fit", "reason": "No payments work"},
        headers=org.headers,
    )
    person = await seeded.get(Profile, uuid.UUID(pid))
    assert person is not None
    dump = await companies_service.export_for_user(seeded, person.user_id)
    [row] = dump["shortlist_feedback"]
    assert row["verdict"] == "not_a_fit" and "created_by" not in row
    await companies_service.delete_for_user(seeded, person.user_id)
    await seeded.commit()
    assert (await seeded.scalars(select(ShortlistFeedback))).all() == []
    assert await seeded.scalar(select(func.count()).select_from(Role)) == 1
