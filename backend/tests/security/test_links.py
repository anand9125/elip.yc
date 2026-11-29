"""Signed links (L3 area 4): unsubscribe, invitation, introduction response.

For each: tampering, expiry, reuse, use by the wrong person, and that opening
the link with a plain GET (what a mail scanner does) changes nothing.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.intros.tokens import make_token as intro_token
from app.companies.models import Introduction, OrgMember
from app.companies.orgs.models import OrgInvitation
from app.companies.orgs.service import invitation_token
from app.delivery.digest.models import DigestSettings
from app.delivery.digest.tokens import make_token as unsubscribe_token
from tests.security.world import World, as_, build_world


def _tamper(token: str) -> list[str]:
    last = token[-1]
    flipped = token[:-1] + ("A" if last != "A" else "B")
    _, _, rest = token.partition(".")
    other_id = uuid.uuid4().hex
    return [flipped, f"{other_id}.{rest}", token + "x", token.replace(".", ""), "", "a.b.c"]


# --- unsubscribe -----------------------------------------------------------------------


async def test_unsubscribe_link_get_changes_nothing(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await build_world(db, client)
    token = unsubscribe_token(uuid.UUID(w.id("profile_a")))
    r = await client.get("/api/delivery/digest/unsubscribe", params={"token": token})
    assert r.status_code == 200 and "<form method='post'" in r.text
    assert await db.scalar(select(DigestSettings)) is None  # nothing written
    for bad in _tamper(token):
        r = await client.post("/api/delivery/digest/unsubscribe", params={"token": bad})
        assert r.status_code in (400, 422), bad
    assert await db.scalar(select(DigestSettings)) is None
    r = await client.post("/api/delivery/digest/unsubscribe", params={"token": token})
    assert r.status_code == 204
    db.expire_all()
    row = await db.scalar(select(DigestSettings))
    assert row is not None and row.enabled is False
    # Reuse is harmless (still off) and the token works only for its own profile.
    r = await client.post("/api/delivery/digest/unsubscribe", params={"token": token})
    assert r.status_code == 204
    rows = (await db.scalars(select(DigestSettings))).all()
    assert [str(x.profile_id) for x in rows] == [w.id("profile_a")]


async def test_unsubscribe_page_escapes_the_token(client: httpx.AsyncClient) -> None:
    r = await client.get(
        "/api/delivery/digest/unsubscribe", params={"token": "'><script>alert(1)</script>"}
    )
    assert r.status_code == 400 and "<script>" not in r.text


# --- invitations -----------------------------------------------------------------------


async def _invitation(db: AsyncSession, w: World, email: str) -> OrgInvitation:
    row = await db.scalar(select(OrgInvitation).where(OrgInvitation.email == email))
    assert row is not None
    return row


async def test_invitation_link_tamper_wrong_person_reuse_expiry(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await build_world(db, client)
    row = await _invitation(db, w, "newbie@acme.test")
    token = invitation_token(row.id)
    newbie = as_("newbie@acme.test")
    for bad in _tamper(token):
        r = await client.post(
            "/api/companies/invitations/accept", json={"token": bad}, headers=newbie
        )
        assert r.status_code in (400, 422), (bad, r.text)
    # The wrong person (another signed-in account) cannot use it.
    r = await client.post(
        "/api/companies/invitations/accept", json={"token": token}, headers=as_(w.cand_b)
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "invitation_wrong_email"
    r = await client.post(
        "/api/companies/invitations/accept", json={"token": token}, headers=newbie
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        "/api/companies/invitations/accept", json={"token": token}, headers=newbie
    )
    assert r.json()["error"]["code"] == "invitation_used"

    r = await client.post(
        f"/api/companies/organizations/{w.id('org_a')}/invitations",
        json={"email": "late@acme.test"},
        headers=as_(w.owner_a),
    )
    late = await _invitation(db, w, "late@acme.test")
    await db.execute(
        update(OrgInvitation)
        .where(OrgInvitation.id == late.id)
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await db.commit()
    r = await client.post(
        "/api/companies/invitations/accept",
        json={"token": invitation_token(late.id)},
        headers=as_("late@acme.test"),
    )
    assert r.json()["error"]["code"] == "invitation_expired"
    members = (await db.scalars(select(OrgMember.user_id))).all()
    assert len(members) == 6  # 5 at the start and newbie; nobody else joined


# --- introduction responses ------------------------------------------------------------


async def _intro(db: AsyncSession, intro_id: uuid.UUID | str) -> Introduction:
    db.expire_all()
    row = await db.scalar(select(Introduction).where(Introduction.id == uuid.UUID(str(intro_id))))
    assert row is not None
    return row


async def _requested_intro(client: httpx.AsyncClient, w: World) -> str:
    r = await client.post(
        "/api/companies/introductions",
        json={"role_id": w.id("role"), "profile_id": w.id("profile_b")},
        headers=as_(w.owner_a),
    )
    assert r.status_code in (200, 201), r.text
    return str(r.json()["id"])


async def test_intro_link_get_changes_nothing_and_tampering_fails(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await build_world(db, client)
    intro_id = await _requested_intro(client, w)
    row = await _intro(db, intro_id)
    assert row is not None and row.expires_at is not None
    token = intro_token(row.id, row.expires_at)
    for action in ("accept", "decline", None):
        params = {"token": token} | ({"action": action} if action else {})
        r = await client.get("/api/introductions/respond", params=params)
        assert r.status_code == 200, r.text
    assert (await _intro(db, row.id)).status == "requested"

    for bad in _tamper(token):
        r = await client.post(
            "/api/introductions/respond", json={"token": bad or "x" * 12, "decision": "accept"}
        )
        assert r.status_code in (400, 404, 422), (bad, r.text)
    # A token re-signed with a later expiry is a different signature: refused.
    longer = intro_token(row.id, row.expires_at + timedelta(days=30))
    forged = longer.rsplit(".", 1)[0] + "." + token.rsplit(".", 1)[1]
    r = await client.post(
        "/api/introductions/respond", json={"token": forged, "decision": "accept"}
    )
    assert r.status_code == 400
    assert (await _intro(db, row.id)).status == "requested"


async def test_intro_link_reuse_and_expiry(db: AsyncSession, client: httpx.AsyncClient) -> None:
    w = await build_world(db, client)
    intro_id = await _requested_intro(client, w)
    row = await _intro(db, intro_id)
    assert row is not None and row.expires_at is not None
    token = intro_token(row.id, row.expires_at)
    r = await client.post(
        "/api/introductions/respond", json={"token": token, "decision": "decline"}
    )
    assert r.status_code == 200, r.text
    # Reuse cannot flip a decline into an accept.
    r = await client.post("/api/introductions/respond", json={"token": token, "decision": "accept"})
    assert r.status_code in (400, 409), r.text
    assert (await _intro(db, row.id)).status == "declined"

    expired = intro_token(row.id, datetime.now(UTC) - timedelta(seconds=1))
    r = await client.post(
        "/api/introductions/respond", json={"token": expired, "decision": "accept"}
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "token_expired"


async def test_intro_link_used_while_signed_in_as_someone_else(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    """The link answers for the person it was sent to, never for whoever is signed in:
    the signed-in neighbour gains nothing and nothing is recorded against them."""
    w = await build_world(db, client)
    intro_id = await _requested_intro(client, w)
    row = await _intro(db, intro_id)
    assert row is not None and row.expires_at is not None
    token = intro_token(row.id, row.expires_at)
    r = await client.post(
        "/api/introductions/respond",
        json={"token": token, "decision": "decline"},
        headers=as_(w.cand_a),
    )
    assert r.status_code == 200
    after = await _intro(db, row.id)
    assert str(after.profile_id) == w.id("profile_b")
    mine = await client.get("/api/introductions", headers=as_(w.cand_a))
    assert intro_id not in mine.text
