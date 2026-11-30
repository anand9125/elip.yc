"""P3-S1: organizations, members, invitations and access."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies import access
from app.companies.access import CurrentMember, Membership
from app.companies.models import Organization, OrgMember
from app.companies.orgs import service as orgs
from app.companies.orgs.models import OrgInvitation
from app.core.account import build_export, delete_account
from app.core.audit_models import AuditLog
from app.core.auth import CurrentUser
from app.core.auth_models import User
from app.core.email import ConsoleEmailSender, get_email_sender
from app.core.errors import ForbiddenError, NotFoundError
from app.delivery.models import Notification
from app.jobs.models import Company
from app.people import profiles
from app.people import service as people
from tests.people.helpers import expected

ADMIN = {"X-Dev-User": "admin@elip.example.com", "X-Dev-Role": "admin"}


def h(email: str) -> dict[str, str]:
    return {"X-Dev-User": email}


@pytest.fixture
def outbox() -> Iterator[ConsoleEmailSender]:
    sender = get_email_sender()
    assert isinstance(sender, ConsoleEmailSender)
    sender.sent.clear()
    yield sender
    sender.sent.clear()


async def request(client: httpx.AsyncClient, email: str, domain: str = "acme.com") -> dict:
    r = await client.post(
        "/api/companies/access-requests",
        json={"name": "Acme", "domain": domain, "note": "We hire Go engineers"},
        headers=h(email),
    )
    assert r.status_code == 201, r.text
    return r.json()


async def approved_org(client: httpx.AsyncClient, owner: str = "owner@acme.com") -> str:
    org = await request(client, owner)
    r = await client.post(
        f"/api/companies/admin/organizations/{org['id']}/approve", json={}, headers=ADMIN
    )
    assert r.status_code == 200, r.text
    return str(org["id"])


def token_from(outbox: ConsoleEmailSender, email: str) -> str:
    msg = [m for m in outbox.sent if m.to == email][-1]
    found = re.search(r"token=([\w.-]+)", msg.text)
    assert found
    return found.group(1)


async def invite_and_accept(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender, org_id: str, email: str
) -> None:
    r = await client.post(
        f"/api/companies/organizations/{org_id}/invitations",
        json={"email": email},
        headers=h("owner@acme.com"),
    )
    assert r.status_code == 202, r.text
    r = await client.post(
        "/api/companies/invitations/accept",
        json={"token": token_from(outbox, email)},
        headers=h(email),
    )
    assert r.status_code == 200, r.text


async def user_id(db: AsyncSession, email: str) -> uuid.UUID:
    uid = await db.scalar(select(User.id).where(User.email == email))
    assert uid is not None
    return uid


# --- access requests ----------------------------------------------------------------


async def test_request_creates_pending_org_owner_and_company(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    org = await request(client, "owner@acme.com", "https://www.Acme.com/jobs")
    assert org["state"] == "pending" and org["domain"] == "acme.com"
    row = await db.get(Organization, uuid.UUID(org["id"]))
    assert row is not None and row.company_id is not None and row.note == "We hire Go engineers"
    company = await db.get(Company, row.company_id)
    assert company is not None and company.domain == "acme.com"
    uid = await user_id(db, "owner@acme.com")
    member = await db.scalar(select(OrgMember).where(OrgMember.user_id == uid))
    assert member is not None and member.role == "owner"
    assert (await db.get(User, uid)).role == "company_member"  # type: ignore[union-attr]

    me = (await client.get("/api/companies/me", headers=h("owner@acme.com"))).json()
    assert me["membership"]["role"] == "owner" and me["membership"]["access"] == "pending"
    assert me["organization"]["state"] == "pending"


async def test_request_is_approved_on_arrival_when_auto_approve_is_on(
    client: httpx.AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "company_auto_approve", True)
    org = await request(client, "owner@acme.com")
    assert org["state"] == "approved"
    me = (await client.get("/api/companies/me", headers=h("owner@acme.com"))).json()
    assert me["membership"]["access"] == "approved"
    row = await db.scalar(
        select(AuditLog).where(
            AuditLog.action == "organization.approved",
            AuditLog.entity_id == uuid.UUID(org["id"]),
        )
    )
    assert row is not None and row.actor_id is None


async def test_any_email_may_ask_when_the_work_email_rule_is_off(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import get_settings

    r = await client.post(
        "/api/companies/access-requests",
        json={"name": "Acme", "domain": "acme.com", "note": None},
        headers=h("someone@gmail.example"),
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "email_outside_domain"
    monkeypatch.setattr(get_settings(), "company_require_work_email", False)
    assert (await request(client, "someone@gmail.example"))["domain"] == "acme.com"


async def test_request_links_an_existing_company_row(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    company = Company(name="Acme Inc", domain="acme.com")
    db.add(company)
    await db.commit()
    org = await request(client, "owner@acme.com")
    row = await db.get(Organization, uuid.UUID(org["id"]))
    assert row is not None and row.company_id == company.id


async def test_duplicate_domain_is_refused(client: httpx.AsyncClient) -> None:
    await request(client, "owner@acme.com")
    r = await client.post(
        "/api/companies/access-requests",
        json={"name": "Acme again", "domain": "ACME.com"},
        headers=h("other@acme.com"),
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "domain_taken"
    assert "invite" in r.json()["error"]["message"]


async def test_me_without_membership(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/companies/me", headers=h("nobody@example.com"))
    assert r.status_code == 200
    assert r.json() == {"membership": None, "organization": None, "instant_access": False}
    assert (await client.get("/api/companies/me")).status_code == 401


# --- approval -----------------------------------------------------------------------


async def test_admin_lists_and_approves(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    org = await request(client, "owner@acme.com")
    listed = (await client.get("/api/companies/admin/organizations", headers=ADMIN)).json()
    assert [o["id"] for o in listed] == [org["id"]]
    assert (
        await client.get("/api/companies/admin/organizations", headers=h("owner@acme.com"))
    ).status_code == 403

    r = await client.post(
        f"/api/companies/admin/organizations/{org['id']}/approve",
        json={"reason": "Real company"},
        headers=ADMIN,
    )
    assert r.status_code == 200 and r.json()["state"] == "approved"
    assert (await client.get("/api/companies/admin/organizations", headers=ADMIN)).json() == []
    uid = await user_id(db, "owner@acme.com")
    notes = (await db.scalars(select(Notification).where(Notification.user_id == uid))).all()
    assert [n.kind for n in notes] == ["organization.approved"]
    assert any(m.to == "owner@acme.com" and "approved" in m.subject for m in outbox.sent)
    actions = set(await db.scalars(select(AuditLog.action)))
    assert {"organization.requested", "organization.approved"} <= actions
    me = (await client.get("/api/companies/me", headers=h("owner@acme.com"))).json()
    assert me["membership"]["access"] == "approved"


async def test_admin_rejects_with_reason(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    org = await request(client, "owner@acme.com")
    url = f"/api/companies/admin/organizations/{org['id']}/reject"
    assert (await client.post(url, json={"reason": ""}, headers=ADMIN)).status_code == 422
    r = await client.post(url, json={"reason": "Not a hiring company"}, headers=ADMIN)
    assert r.status_code == 200
    assert r.json()["state"] == "rejected" and r.json()["decision_reason"] == "Not a hiring company"
    uid = await user_id(db, "owner@acme.com")
    note = await db.scalar(select(Notification).where(Notification.user_id == uid))
    assert note is not None and note.kind == "organization.rejected"
    assert note.payload["reason"] == "Not a hiring company"
    assert any("Not a hiring company" in m.text for m in outbox.sent if m.to == "owner@acme.com")
    me = (await client.get("/api/companies/me", headers=h("owner@acme.com"))).json()
    assert me["organization"]["state"] == "rejected"
    r = await client.get(f"/api/companies/organizations/{org['id']}", headers=h("owner@acme.com"))
    assert r.status_code == 403


# --- access contract ----------------------------------------------------------------


async def test_pending_org_gets_403_and_non_member_404(client: httpx.AsyncClient) -> None:
    org = await request(client, "owner@acme.com")
    r = await client.get(f"/api/companies/organizations/{org['id']}", headers=h("owner@acme.com"))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "organization_pending"

    r = await client.get(f"/api/companies/organizations/{org['id']}", headers=h("x@other.com"))
    assert r.status_code == 404
    r = await client.get(f"/api/companies/organizations/{uuid.uuid4()}", headers=h("x@other.com"))
    assert r.status_code == 404
    # Admins pass for any organization.
    r = await client.get(f"/api/companies/organizations/{org['id']}", headers=ADMIN)
    assert r.status_code == 200


async def test_require_member_contract(client: httpx.AsyncClient, db: AsyncSession) -> None:
    org = await request(client, "owner@acme.com")
    org_id = uuid.UUID(org["id"])
    uid = await user_id(db, "owner@acme.com")
    owner = CurrentUser(id=uid, email="owner@acme.com", role="company_member")  # type: ignore[arg-type]
    stranger = CurrentUser(id=uuid.uuid4(), email="s@x.com", role="candidate")  # type: ignore[arg-type]
    admin = CurrentUser(id=uuid.uuid4(), email="a@x.com", role="admin")  # type: ignore[arg-type]

    assert await access.get_membership(db, uid) == Membership(org_id, uid, "owner", "pending")
    assert await access.get_membership(db, stranger.id) is None
    with pytest.raises(ForbiddenError) as forbidden:
        await access.require_member(db, owner)
    assert forbidden.value.code == "organization_pending"
    with pytest.raises(NotFoundError):
        await access.require_member(db, stranger, org_id)
    with pytest.raises(NotFoundError):
        await access.require_member(db, stranger)
    with pytest.raises(NotFoundError):
        await access.require_member(db, owner, uuid.uuid4())
    got = await access.require_member(db, admin, org_id)
    assert got.organization_id == org_id and got.role == "owner"

    await db.execute(update(Organization).values(access="approved"))
    await db.commit()
    assert (await access.require_member(db, owner)).access == "approved"
    assert (await access.require_member(db, owner, org_id)).role == "owner"


async def test_current_member_dependency_reads_the_path(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    org_id = await approved_org(client)
    app = FastAPI()

    @app.get("/x/{organization_id}")
    async def with_path(member: CurrentMember) -> dict[str, str]:
        return {"org": str(member.organization_id), "role": member.role}

    @app.get("/y")
    async def without(member: CurrentMember) -> dict[str, str]:
        return {"org": str(member.organization_id)}

    from app.core.errors import install_error_handlers

    install_error_handlers(app)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t"
    ) as http:
        r = await http.get(f"/x/{org_id}", headers=h("owner@acme.com"))
        assert r.json() == {"org": org_id, "role": "owner"}
        assert (await http.get("/y", headers=h("owner@acme.com"))).json() == {"org": org_id}
        assert (
            await http.get(f"/x/{uuid.uuid4()}", headers=h("owner@acme.com"))
        ).status_code == 404
        assert (await http.get("/y", headers=h("x@other.com"))).status_code == 404
        assert (await http.get("/y")).status_code == 401


# --- invitations --------------------------------------------------------------------


async def test_invite_and_accept(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    await invite_and_accept(client, outbox, org_id, "dev@acme.com")
    me = (await client.get("/api/companies/me", headers=h("dev@acme.com"))).json()
    assert me["membership"]["role"] == "member" and me["organization"]["state"] == "approved"
    members = (
        await client.get(
            f"/api/companies/organizations/{org_id}/members", headers=h("dev@acme.com")
        )
    ).json()
    assert [(m["email"], m["role"]) for m in members] == [
        ("owner@acme.com", "owner"),
        ("dev@acme.com", "member"),
    ]
    assert (await db.get(User, await user_id(db, "dev@acme.com"))).role == "company_member"  # type: ignore[union-attr]


async def test_invite_answer_does_not_reveal_accounts(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    db.add(User(email="known@acme.com", name="Known"))
    await db.commit()
    url = f"/api/companies/organizations/{org_id}/invitations"
    known = await client.post(url, json={"email": "known@acme.com"}, headers=h("owner@acme.com"))
    unknown = await client.post(url, json={"email": "new@acme.com"}, headers=h("owner@acme.com"))
    assert known.status_code == unknown.status_code == 202
    assert known.json().keys() == unknown.json().keys() == {"sent", "email", "expires_at"}
    listed = (await client.get(url, headers=h("owner@acme.com"))).json()
    assert {i["email"] for i in listed} == {"known@acme.com", "new@acme.com"}


async def test_only_owners_invite(client: httpx.AsyncClient, outbox: ConsoleEmailSender) -> None:
    org_id = await approved_org(client)
    await invite_and_accept(client, outbox, org_id, "dev@acme.com")
    r = await client.post(
        f"/api/companies/organizations/{org_id}/invitations",
        json={"email": "x@acme.com"},
        headers=h("dev@acme.com"),
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "owner_only"


async def test_invite_outside_domain_unless_admin_allows(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    url = f"/api/companies/organizations/{org_id}/invitations"
    r = await client.post(url, json={"email": "friend@gmail.com"}, headers=h("owner@acme.com"))
    assert r.status_code == 400 and r.json()["error"]["code"] == "email_outside_domain"
    ok = await client.post(url, json={"email": "eu@eu.acme.com"}, headers=h("owner@acme.com"))
    assert ok.status_code == 202
    r = await client.patch(
        f"/api/companies/admin/organizations/{org_id}",
        json={"allow_any_email_domain": True},
        headers=ADMIN,
    )
    assert r.status_code == 200
    r = await client.post(url, json={"email": "friend@gmail.com"}, headers=h("owner@acme.com"))
    assert r.status_code == 202


async def test_expired_invitation(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    await client.post(
        f"/api/companies/organizations/{org_id}/invitations",
        json={"email": "dev@acme.com"},
        headers=h("owner@acme.com"),
    )
    await db.execute(update(OrgInvitation).values(expires_at=datetime.now(UTC) - timedelta(1)))
    await db.commit()
    r = await client.post(
        "/api/companies/invitations/accept",
        json={"token": token_from(outbox, "dev@acme.com")},
        headers=h("dev@acme.com"),
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "invitation_expired"


async def test_revoke_invitation(client: httpx.AsyncClient, outbox: ConsoleEmailSender) -> None:
    """L4: an owner ends an open invitation; its link stops working at once."""
    org_id = await approved_org(client)
    url = f"/api/companies/organizations/{org_id}/invitations"
    await client.post(url, json={"email": "dev@acme.com"}, headers=h("owner@acme.com"))
    [row] = (await client.get(url, headers=h("owner@acme.com"))).json()
    # Members cannot; owners can, once.
    await invite_and_accept(client, outbox, org_id, "mem@acme.com")
    r = await client.delete(f"{url}/{row['id']}", headers=h("mem@acme.com"))
    assert r.status_code == 403
    r = await client.delete(f"{url}/{row['id']}", headers=h("owner@acme.com"))
    assert r.status_code == 204, r.text
    assert (
        await client.delete(f"{url}/{row['id']}", headers=h("owner@acme.com"))
    ).status_code == 404
    assert [i["email"] for i in (await client.get(url, headers=h("owner@acme.com"))).json()] == []
    r = await client.post(
        "/api/companies/invitations/accept",
        json={"token": token_from(outbox, "dev@acme.com")},
        headers=h("dev@acme.com"),
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "invitation_invalid"


async def test_reused_invitation(client: httpx.AsyncClient, outbox: ConsoleEmailSender) -> None:
    org_id = await approved_org(client)
    await invite_and_accept(client, outbox, org_id, "dev@acme.com")
    # The same link a second time.
    r = await client.post(
        "/api/companies/invitations/accept",
        json={"token": token_from(outbox, "dev@acme.com")},
        headers=h("dev@acme.com"),
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "invitation_used"


async def test_tampered_and_replaced_invitation(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    url = f"/api/companies/organizations/{org_id}/invitations"
    await client.post(url, json={"email": "dev@acme.com"}, headers=h("owner@acme.com"))
    first = token_from(outbox, "dev@acme.com")
    await client.post(url, json={"email": "dev@acme.com"}, headers=h("owner@acme.com"))
    accept = "/api/companies/invitations/accept"
    tampered = first[:-4] + ("0000" if not first.endswith("0000") else "1111")
    r = await client.post(accept, json={"token": tampered}, headers=h("dev@acme.com"))
    assert r.json()["error"]["code"] == "invitation_invalid"
    r = await client.post(accept, json={"token": first}, headers=h("dev@acme.com"))
    assert r.json()["error"]["code"] == "invitation_invalid"  # replaced by the newer one
    r = await client.post(
        accept, json={"token": token_from(outbox, "dev@acme.com")}, headers=h("dev@acme.com")
    )
    assert r.status_code == 200


async def test_wrong_email_cannot_accept(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    await client.post(
        f"/api/companies/organizations/{org_id}/invitations",
        json={"email": "dev@acme.com"},
        headers=h("owner@acme.com"),
    )
    r = await client.post(
        "/api/companies/invitations/accept",
        json={"token": token_from(outbox, "dev@acme.com")},
        headers=h("someone@acme.com"),
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "invitation_wrong_email"
    me = (await client.get("/api/companies/me", headers=h("someone@acme.com"))).json()
    assert me["membership"] is None


# --- members ------------------------------------------------------------------------


async def test_last_owner_is_protected(client: httpx.AsyncClient, db: AsyncSession) -> None:
    org_id = await approved_org(client)
    uid = await user_id(db, "owner@acme.com")
    base = f"/api/companies/organizations/{org_id}/members/{uid}"
    r = await client.patch(base, json={"role": "member"}, headers=h("owner@acme.com"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "last_owner"
    r = await client.delete(base, headers=h("owner@acme.com"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "last_owner"


async def test_role_change(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    await invite_and_accept(client, outbox, org_id, "dev@acme.com")
    dev = await user_id(db, "dev@acme.com")
    owner = await user_id(db, "owner@acme.com")
    members = f"/api/companies/organizations/{org_id}/members"
    # A member cannot promote themselves.
    r = await client.patch(f"{members}/{dev}", json={"role": "owner"}, headers=h("dev@acme.com"))
    assert r.status_code == 403
    r = await client.patch(f"{members}/{dev}", json={"role": "owner"}, headers=h("owner@acme.com"))
    assert r.status_code == 200 and r.json()["role"] == "owner"
    # Now two owners: the first may step down.
    r = await client.patch(f"{members}/{owner}", json={"role": "member"}, headers=h("dev@acme.com"))
    assert r.status_code == 200 and r.json()["role"] == "member"
    r = await client.patch(f"{members}/{dev}", json={"role": "boss"}, headers=h("dev@acme.com"))
    assert r.status_code == 422
    assert "org_member.role_changed" in set(await db.scalars(select(AuditLog.action)))


async def test_removal(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    await invite_and_accept(client, outbox, org_id, "dev@acme.com")
    await invite_and_accept(client, outbox, org_id, "dev2@acme.com")
    dev = await user_id(db, "dev@acme.com")
    dev2 = await user_id(db, "dev2@acme.com")
    members = f"/api/companies/organizations/{org_id}/members"
    # A member cannot remove someone else, but may leave.
    assert (await client.delete(f"{members}/{dev2}", headers=h("dev@acme.com"))).status_code == 403
    assert (await client.delete(f"{members}/{dev2}", headers=h("dev2@acme.com"))).status_code == 204
    assert (await client.delete(f"{members}/{dev}", headers=h("owner@acme.com"))).status_code == 204
    r = await client.get(f"/api/companies/organizations/{org_id}", headers=h("dev@acme.com"))
    assert r.status_code == 404
    left = (await client.get(members, headers=h("owner@acme.com"))).json()
    assert [m["email"] for m in left] == ["owner@acme.com"]


# --- profile ------------------------------------------------------------------------


async def test_profile_read_and_edit(client: httpx.AsyncClient, outbox: ConsoleEmailSender) -> None:
    org_id = await approved_org(client)
    await invite_and_accept(client, outbox, org_id, "dev@acme.com")
    url = f"/api/companies/organizations/{org_id}"
    body = {"name": "Acme Corp", "description": "Payments infrastructure"}
    assert (await client.patch(url, json=body, headers=h("dev@acme.com"))).status_code == 403
    r = await client.patch(url, json=body, headers=h("owner@acme.com"))
    assert r.status_code == 200
    got = (await client.get(url, headers=h("dev@acme.com"))).json()
    assert got["name"] == "Acme Corp" and got["description"] == "Payments infrastructure"
    assert got["domain"] == "acme.com"


# --- a member's own profile is hidden from their organization ------------------------


async def test_member_profile_is_hidden_from_own_org(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    other_org = await request(client, "boss@globex.com", "globex.com")
    # dev@acme.com is a candidate with a visible profile ...
    dev = User(email="dev@acme.com", name="Dev", role="candidate")
    db.add(dev)
    await db.flush()
    row = await profiles.get_or_create_for_user(db, dev.id)
    await profiles.write_data(db, row, expected("asha-rao"))
    await profiles.embed_profile(db, row)
    await db.commit()
    org = uuid.UUID(org_id)
    globex = uuid.UUID(other_org["id"])
    assert await people.get_profile_for_company(db, row.id, org) is not None
    # ... and joins Acme: Acme no longer sees them, Globex still does.
    await invite_and_accept(client, outbox, org_id, "dev@acme.com")
    assert await people.get_profile_for_company(db, row.id, org) is None
    hits = await people.search_profiles(db, organization_id=org, limit=50)
    assert row.id not in {hit.profile.id for hit in hits}
    assert await people.get_profile_for_company(db, row.id, globex) is not None
    # They are still a candidate: their own profile is theirs.
    assert await people.get_profile_for_user(db, dev.id) is not None


# --- export and delete --------------------------------------------------------------


async def test_export_and_delete_invitations(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    await client.post(
        f"/api/companies/organizations/{org_id}/invitations",
        json={"email": "dev@acme.com"},
        headers=h("owner@acme.com"),
    )
    dev = User(email="dev@acme.com", name="Dev")
    db.add(dev)
    await db.commit()
    data = await build_export(db, dev.id)
    assert [i["email"] for i in data["org_invitations"]] == ["dev@acme.com"]
    owner = await user_id(db, "owner@acme.com")
    assert len((await build_export(db, owner))["org_invitations"]) == 1  # sent by the owner

    assert await delete_account(db, dev.id)
    assert (await db.scalars(select(OrgInvitation))).all() == []


async def test_last_owner_deleting_account_closes_org(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    await invite_and_accept(client, outbox, org_id, "dev@acme.com")
    owner = await user_id(db, "owner@acme.com")
    assert await delete_account(db, owner)
    db.expire_all()
    org = await db.get(Organization, uuid.UUID(org_id))
    assert org is not None and org.closed_at is not None and org.access == "pending"
    me = (await client.get("/api/companies/me", headers=h("dev@acme.com"))).json()
    assert me["organization"]["state"] == "closed"
    r = await client.get(f"/api/companies/organizations/{org_id}", headers=h("dev@acme.com"))
    assert r.status_code == 403
    assert "organization.closed" in set(await db.scalars(select(AuditLog.action)))


async def test_owner_with_co_owner_deleting_account_keeps_org_open(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    org_id = await approved_org(client)
    await invite_and_accept(client, outbox, org_id, "dev@acme.com")
    dev = await user_id(db, "dev@acme.com")
    await client.patch(
        f"/api/companies/organizations/{org_id}/members/{dev}",
        json={"role": "owner"},
        headers=h("owner@acme.com"),
    )
    assert await delete_account(db, await user_id(db, "owner@acme.com"))
    db.expire_all()
    org = await db.get(Organization, uuid.UUID(org_id))
    assert org is not None and org.closed_at is None and orgs.state_of(org) == "approved"
