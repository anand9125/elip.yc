"""Applying to a hosted role, and the company reading it (P3-S4)."""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.applications.models import RoleApplication
from app.companies.models import Introduction, OrgMember, Role
from app.core.account import build_export, delete_account
from app.core.email import ConsoleEmailSender
from app.core.errors import NotFoundError
from app.core.files import get_file_store
from app.delivery.models import Notification
from app.people.models import EmployerBlock, Profile
from tests.companies.applications.conftest import (
    PHONE,
    PRIMARY_PDF,
    TAILORED_PDF,
    Person,
    World,
    as_,
    make_world,
)

APPS = "/api/applications"
CO = "/api/companies"


async def _apply(
    client: httpx.AsyncClient, w: World, p: Person, tailored: uuid.UUID | None = None
) -> httpx.Response:
    body: dict[str, str | None] = {"job_id": str(w.job_id)}
    if tailored is not None:
        body["tailored_resume_id"] = str(tailored)
    return await client.post(APPS, json=body, headers=as_(p.email))


async def _kinds(db: AsyncSession, user_id: uuid.UUID) -> list[str]:
    db.expire_all()
    return list(
        await db.scalars(
            select(Notification.kind)
            .where(Notification.user_id == user_id)
            .order_by(Notification.created_at)
        )
    )


async def test_options_show_consent_before_the_click(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    got = await client.get(
        f"{APPS}/options", params={"job_id": str(w.job_id)}, headers=as_(p.email)
    )
    assert got.status_code == 200, got.text
    o = got.json()
    assert o["can_apply"] is True and o["company"] == "Acme"
    assert "Acme receives the resume you choose and your contact details" in o["consent_text"]
    assert o["primary_resume"]["file_name"] == "asha-cv.pdf"
    # Only the approved tailored resume is offered, not the draft.
    assert [t["id"] for t in o["tailored_resumes"]] == [str(p.tailored_id)]


async def test_apply_with_approved_tailored_resume(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    got = await _apply(client, w, p, p.tailored_id)
    assert got.status_code == 201, got.text
    a = got.json()
    assert a["state"] == "submitted" and a["resume_source"] == "tailored"
    assert a["review_status"] == "new" and a["can_withdraw"] is True
    assert "Acme" in a["consent_text"]

    row = await db.get(RoleApplication, uuid.UUID(a["id"]))
    assert row is not None and row.file_key
    assert await get_file_store().get(row.file_key) == TAILORED_PDF

    # Both sides are told, in the app and by email.
    assert await _kinds(db, p.user_id) == ["application_sent"]
    assert await _kinds(db, w.member_id) == ["application_received"]
    tos = sorted(m.to for m in outbox.sent)
    assert tos == sorted([p.email, w.member_email])
    member_mail = next(m for m in outbox.sent if m.to == w.member_email)
    assert p.contact_email not in member_mail.text and PHONE not in member_mail.text

    # The candidate's list.
    mine = (await client.get(APPS, headers=as_(p.email))).json()
    assert [m["id"] for m in mine] == [a["id"]]


async def test_apply_with_primary_resume(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db)
    p = w.people[1]
    await db.commit()
    got = await _apply(client, w, p)
    assert got.status_code == 201, got.text
    assert got.json()["resume_source"] == "primary"
    assert got.json()["file_name"] == "asha-cv.pdf"


async def test_unapproved_draft_and_other_peoples_resumes_refused(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await make_world(db)
    p, q = w.people[0], w.people[1]
    await db.commit()
    got = await _apply(client, w, p, p.draft_id)
    assert got.status_code == 409 and got.json()["error"]["code"] == "resume_not_approved"
    got = await _apply(client, w, p, q.tailored_id)
    assert got.status_code == 404
    got = await _apply(client, w, p, uuid.uuid4())
    assert got.status_code == 404
    assert await db.scalar(select(func.count()).select_from(RoleApplication)) == 0


async def test_duplicate_apply(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    assert (await _apply(client, w, p)).status_code == 201
    got = await _apply(client, w, p, p.tailored_id)
    assert got.status_code == 409 and got.json()["error"]["code"] == "already_applied"
    o = (
        await client.get(f"{APPS}/options", params={"job_id": str(w.job_id)}, headers=as_(p.email))
    ).json()
    assert o["can_apply"] is False and o["reason"] == "already_applied"


async def test_withdraw_before_opening(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db)
    p = w.people[1]  # not on the shortlist: the application made the introduction
    await db.commit()
    a = (await _apply(client, w, p)).json()
    row = await db.get(RoleApplication, uuid.UUID(a["id"]))
    assert row is not None and row.made_introduction
    key = row.file_key
    got = await client.post(f"{APPS}/{a['id']}/withdraw", headers=as_(p.email))
    assert got.status_code == 200, got.text
    assert got.json()["state"] == "withdrawn" and got.json()["can_withdraw"] is False
    # The file is gone, the company no longer sees it, nor its introduction.
    try:
        await get_file_store().get(str(key))
        raise AssertionError("file still there")
    except NotFoundError:
        pass
    listed = (
        await client.get(f"{CO}/roles/{w.role_id}/applications", headers=as_(w.member_email))
    ).json()
    assert listed["items"] == []
    assert (
        await client.get(f"{CO}/applications/{a['id']}", headers=as_(w.member_email))
    ).status_code == 404
    intros = (
        await client.get(
            f"{CO}/introductions", params={"role_id": str(w.role_id)}, headers=as_(w.member_email)
        )
    ).json()
    assert intros == []
    # Withdrawing twice; and applying again later works.
    assert (
        await client.post(f"{APPS}/{a['id']}/withdraw", headers=as_(p.email))
    ).status_code == 409
    again = await _apply(client, w, p, p.tailored_id)
    assert again.status_code == 201 and again.json()["id"] == a["id"]


async def test_withdraw_after_opening_refused(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    a = (await _apply(client, w, p)).json()
    opened = await client.get(f"{CO}/applications/{a['id']}", headers=as_(w.member_email))
    assert opened.status_code == 200
    got = await client.post(f"{APPS}/{a['id']}/withdraw", headers=as_(p.email))
    assert got.status_code == 409 and got.json()["error"]["code"] == "already_opened"


async def test_blocked_employer_refused(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db)
    p = w.people[0]
    db.add(EmployerBlock(profile_id=p.profile_id, company_domain="acme.com"))
    await db.commit()
    got = await _apply(client, w, p)
    assert got.status_code == 403
    err = got.json()["error"]
    assert err["code"] == "employer_blocked" and "hidden your profile from Acme" in err["message"]
    o = (
        await client.get(f"{APPS}/options", params={"job_id": str(w.job_id)}, headers=as_(p.email))
    ).json()
    assert o["can_apply"] is False and o["reason"] == "employer_blocked"


async def test_own_organization_refused(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db)
    p = w.people[0]
    db.add(OrgMember(organization_id=w.org_id, user_id=p.user_id, role="member"))
    await db.commit()
    got = await _apply(client, w, p)
    assert got.status_code == 403 and got.json()["error"]["code"] == "own_organization"


async def test_closed_role_and_scraped_job(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.execute(update(Role).where(Role.id == w.role_id).values(status="paused"))
    await db.commit()
    got = await _apply(client, w, p)
    assert got.status_code == 409 and got.json()["error"]["code"] == "role_not_open"
    got = await client.post(APPS, json={"job_id": str(uuid.uuid4())}, headers=as_(p.email))
    assert got.status_code == 404


async def test_company_list_open_download_status(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db, shortlisted=1)
    p, q = w.people[0], w.people[1]  # p is on the shortlist, q is not
    await db.commit()
    a = (await _apply(client, w, p, p.tailored_id)).json()
    b = (await _apply(client, w, q)).json()
    head = as_(w.member_email)

    listed = (await client.get(f"{CO}/roles/{w.role_id}/applications", headers=head)).json()
    by_id = {i["id"]: i for i in listed["items"]}
    assert by_id[a["id"]]["applied_directly"] is False
    assert by_id[b["id"]]["applied_directly"] is True
    assert all(i["contact"] is None and i["opened_at"] is None for i in listed["items"])
    assert by_id[a["id"]]["profile"]["headline"] == "Backend engineer, payments"

    outbox.sent.clear()
    opened = await client.get(f"{CO}/applications/{a['id']}", headers=head)
    assert opened.status_code == 200, opened.text
    o = opened.json()
    assert o["opened_at"] is not None
    assert o["contact"] == {"name": p.name, "email": p.contact_email, "phone": PHONE}
    assert "application_opened" in await _kinds(db, p.user_id)
    assert [m.to for m in outbox.sent] == [p.email]
    # A second open does not tell the person again.
    await client.get(f"{CO}/applications/{a['id']}", headers=head)
    assert (await _kinds(db, p.user_id)).count("application_opened") == 1
    mine = (await client.get(f"{APPS}/{a['id']}", headers=as_(p.email))).json()
    assert mine["opened_at"] is not None and mine["can_withdraw"] is False

    pdf = await client.get(o["resume_url"], headers=head)
    assert pdf.status_code == 200 and pdf.content == TAILORED_PDF
    assert pdf.headers["content-type"] == "application/pdf"
    pdf = await client.get(f"{CO}/applications/{b['id']}/resume", headers=head)
    assert pdf.content == PRIMARY_PDF

    outbox.sent.clear()
    for status in ("reviewing", "interview", "rejected", "offer"):
        got = await client.post(
            f"{CO}/applications/{a['id']}/status", json={"status": status}, headers=head
        )
        assert got.status_code == 200 and got.json()["review_status"] == status
    assert (await _kinds(db, p.user_id)).count("application_status") == 4
    assert len(outbox.sent) == 4 and "interviews" in outbox.sent[1].text
    bad = await client.post(
        f"{CO}/applications/{a['id']}/status", json={"status": "new"}, headers=head
    )
    assert bad.status_code == 422
    # Setting a status on an unopened application opens it.
    got = await client.post(
        f"{CO}/applications/{b['id']}/status", json={"status": "reviewing"}, headers=head
    )
    assert got.json()["opened_at"] is not None
    assert "application_opened" in await _kinds(db, q.user_id)
    actions = set(
        await db.scalars(text("SELECT action FROM audit_log WHERE entity_type='role_applications'"))
    )
    assert {
        "application.submitted",
        "application.opened",
        "application.resume_downloaded",
        "application.status_changed",
    } <= actions


async def test_cross_organization_isolation(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db)
    other = await make_world(db, name="Globex", domain="globex.com", people=0)
    p = w.people[0]
    await db.commit()
    a = (await _apply(client, w, p)).json()
    head = as_(other.member_email)
    assert (
        await client.get(f"{CO}/roles/{w.role_id}/applications", headers=head)
    ).status_code == 404
    for path in (f"{CO}/applications/{a['id']}", f"{CO}/applications/{a['id']}/resume"):
        assert (await client.get(path, headers=head)).status_code == 404
    got = await client.post(
        f"{CO}/applications/{a['id']}/status", json={"status": "offer"}, headers=head
    )
    assert got.status_code == 404
    assert (
        await client.get(f"{CO}/roles/{w.role_id}/public-page", headers=head)
    ).status_code == 404
    # Another candidate cannot read or withdraw it.
    q = w.people[1]
    assert (await client.get(f"{APPS}/{a['id']}", headers=as_(q.email))).status_code == 404
    assert (
        await client.post(f"{APPS}/{a['id']}/withdraw", headers=as_(q.email))
    ).status_code == 404
    # A non-member gets 404 on the company side.
    assert (
        await client.get(f"{CO}/roles/{w.role_id}/applications", headers=as_(q.email))
    ).status_code == 404


async def test_application_is_an_accepted_introduction(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await make_world(db, shortlisted=2)
    p, q = w.people[0], w.people[1]
    # q already had an open request from the company: applying accepts it.
    requested = Introduction(
        role_id=w.role_id, profile_id=q.profile_id, requested_by=w.member_id, status="requested"
    )
    db.add(requested)
    await db.commit()

    a = (await _apply(client, w, p)).json()
    row = await db.get(RoleApplication, uuid.UUID(a["id"]))
    assert row is not None and row.introduction_id is not None and row.made_introduction
    intro = await db.get(Introduction, row.introduction_id)
    assert intro is not None and intro.status == "accepted"
    assert intro.introduced_at == row.submitted_at and intro.profile_id == p.profile_id

    b = (await _apply(client, w, q)).json()
    rowb = await db.get(RoleApplication, uuid.UUID(b["id"]))
    assert rowb is not None and rowb.introduction_id == requested.id and not rowb.made_introduction
    await db.refresh(requested)
    assert requested.status == "accepted" and requested.introduced_at == rowb.submitted_at

    # The company's introductions now show both as accepted, with contact details.
    intros = (
        await client.get(
            f"{CO}/introductions", params={"role_id": str(w.role_id)}, headers=as_(w.member_email)
        )
    ).json()
    assert sorted(i["status"] for i in intros) == ["accepted", "accepted"]
    count = await db.scalar(
        select(func.count()).select_from(Introduction).where(Introduction.role_id == w.role_id)
    )
    assert count == 2


async def test_hidden_profile_keeps_the_application(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    a = (await _apply(client, w, p)).json()
    await db.execute(update(Profile).where(Profile.id == p.profile_id).values(visibility="hidden"))
    await db.commit()
    head = as_(w.member_email)
    listed = (await client.get(f"{CO}/roles/{w.role_id}/applications", headers=head)).json()
    assert [i["id"] for i in listed["items"]] == [a["id"]]
    assert listed["items"][0]["profile"] is None and listed["items"][0]["name"] == p.name
    opened = (await client.get(f"{CO}/applications/{a['id']}", headers=head)).json()
    assert opened["contact"]["email"] == p.contact_email
    assert (await client.get(opened["resume_url"], headers=head)).status_code == 200


async def test_export_and_delete(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await make_world(db, shortlisted=0)
    p, q = w.people[0], w.people[1]
    await db.commit()
    a = (await _apply(client, w, p, p.tailored_id)).json()
    b = (await _apply(client, w, q)).json()
    await client.get(f"{CO}/applications/{b['id']}", headers=as_(w.member_email))  # opened

    export = await build_export(db, p.user_id)
    assert [r["id"] for r in export["role_applications"]] == [a["id"]]
    assert "opened_by" not in export["role_applications"][0]
    member_export = await build_export(db, w.member_id)
    assert member_export["role_applications"] == []

    rows = {r.id: r for r in (await db.scalars(select(RoleApplication))).all()}
    key_a = rows[uuid.UUID(a["id"])].file_key
    key_b = rows[uuid.UUID(b["id"])].file_key
    intro_a = rows[uuid.UUID(a["id"])].introduction_id
    intro_b = rows[uuid.UUID(b["id"])].introduction_id
    await db.commit()

    assert await delete_account(db, p.user_id)
    assert await delete_account(db, q.user_id)
    db.expire_all()
    store = get_file_store()
    for key in (key_a, key_b):
        try:
            await store.get(str(key))
            raise AssertionError("file still there")
        except NotFoundError:
            pass
    left = (await db.scalars(select(RoleApplication))).all()
    assert all(r.profile_id is None and r.file_key is None for r in left)
    assert all(r.state == "withdrawn" and r.withdrawn_reason == "deleted" for r in left)
    # The unopened application's introduction is gone; the opened one survives
    # anonymised as an accepted introduction (B39).
    assert await db.get(Introduction, intro_a) is None
    kept = await db.get(Introduction, intro_b)
    assert kept is not None and kept.status == "accepted" and kept.profile_id is None
    listed = (
        await client.get(f"{CO}/roles/{w.role_id}/applications", headers=as_(w.member_email))
    ).json()
    assert listed["items"] == []


async def test_hire_on_an_application_introduction_carries_the_fee(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    from app.companies.hires import service as hires_service

    w = await make_world(db, shortlisted=0)
    p = w.people[0]
    await db.commit()
    a = (await _apply(client, w, p)).json()
    row = await db.get(RoleApplication, uuid.UUID(a["id"]))
    assert row is not None and row.introduction_id is not None
    intro = await db.get(Introduction, row.introduction_id)
    assert intro is not None and intro.requested_by is None and intro.status == "accepted"
    await db.commit()
    today = hires_service.today().isoformat()
    got = await client.post(
        f"{CO}/hires",
        json={
            "introduction_id": str(row.introduction_id),
            "offer_signed_date": today,
            "start_date": today,
            "base_salary": 4_500_000,
            "currency": "INR",
        },
        headers=as_(w.member_email),
    )
    assert got.status_code == 201, got.text
    hire = got.json()
    assert hire["status"] == "invoiced" and hire["fee_amount"] > 0


async def test_hosted_job_goes_through_applications_only(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    got = await client.post(
        "/api/delivery/applications",
        json={"tailored_resume_id": str(p.tailored_id)},
        headers=as_(p.email),
    )
    assert got.status_code == 409 and got.json()["error"]["code"] == "apply_in_product"
    assert "/api/applications" in got.json()["error"]["message"]
    listed = (await client.get("/api/delivery/tailored-resumes", headers=as_(p.email))).json()
    assert {i["applied"] for i in listed["items"]} == {False}
    # Applying here (even with the primary resume) marks that job's tailored resumes applied.
    assert (await _apply(client, w, p)).status_code == 201
    listed = (await client.get("/api/delivery/tailored-resumes", headers=as_(p.email))).json()
    assert {i["applied"] for i in listed["items"]} == {True}
