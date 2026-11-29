"""Signed links, limits, withdrawal, isolation, export and deletion."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.intros.tokens import make_token
from app.companies.models import Introduction, Role, Shortlist
from app.contracts import ProfileVisibility
from app.core.email import ConsoleEmailSender
from app.people import service as people_service
from tests.companies.intros.conftest import World, as_, make_org, make_world

BASE = "/api/companies/introductions"


async def _request(client: httpx.AsyncClient, w: World, i: int = 0) -> httpx.Response:
    return await client.post(
        BASE,
        json={"role_id": str(w.role_id), "profile_id": str(w.people[i].profile_id)},
        headers=as_(w.member_email),
    )


def _token_from(outbox: ConsoleEmailSender) -> str:
    from urllib.parse import parse_qs, urlparse

    line = next(x for x in outbox.sent[-1].text.splitlines() if x.startswith("Say yes: "))
    return parse_qs(urlparse(line.removeprefix("Say yes: ")).query)["token"][0]


# --- the email link -----------------------------------------------------------------


async def test_link_opens_a_confirm_step_then_accepts(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    await db.commit()
    intro_id = (await _request(client, w)).json()["id"]
    token = _token_from(outbox)

    seen = await client.get(
        "/api/introductions/respond", params={"token": token, "action": "accept"}
    )
    assert seen.status_code == 200, seen.text
    assert seen.json()["action"] == "accept" and seen.json()["can_respond"] is True
    assert seen.json()["introduction"]["company"] == "Acme"
    row = await db.get(Introduction, intro_id)
    assert row is not None and row.status == "requested"  # opening the link changed nothing

    done = await client.post(
        "/api/introductions/respond", json={"token": token, "decision": "accept"}
    )
    assert done.status_code == 200 and done.json()["status"] == "accepted"
    assert len(outbox.sent) == 3  # request + one to each side
    again = await client.post(
        "/api/introductions/respond", json={"token": token, "decision": "decline"}
    )
    assert again.status_code == 409
    after = await client.get("/api/introductions/respond", params={"token": token})
    assert after.json()["can_respond"] is False


async def test_link_decline_with_reason(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    await db.commit()
    intro_id = (await _request(client, w)).json()["id"]
    done = await client.post(
        "/api/introductions/respond",
        json={"token": _token_from(outbox), "decision": "decline", "reason": "Not now"},
    )
    assert done.status_code == 200 and done.json()["status"] == "declined"
    read = await client.get(f"{BASE}/{intro_id}", headers=as_(w.member_email))
    assert read.json()["status"] == "declined" and "Not now" not in read.text


async def test_tampered_and_expired_tokens_are_refused(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    await db.commit()
    intro_id = (await _request(client, w)).json()["id"]
    good = _token_from(outbox)
    head, exp, sig = good.split(".")
    other = (await _request(client, w, 1)).json()["id"]
    bad_tokens = [
        f"{head}.{exp}.{sig[:-2]}xx",  # changed signature
        f"{head}.{int(exp) + 86400}.{sig}",  # pushed expiry
        f"{other.replace('-', '')}.{exp}.{sig}",  # another request's id
        "nonsense",
        f"{head}.{exp}.",
    ]
    for bad in bad_tokens:
        got = await client.post(
            "/api/introductions/respond", json={"token": bad, "decision": "accept"}
        )
        assert got.status_code == 400 and got.json()["error"]["code"] == "invalid_token", bad
        seen = await client.get("/api/introductions/respond", params={"token": bad})
        assert seen.status_code == 400

    import uuid

    expired = make_token(uuid.UUID(intro_id), datetime.now(UTC) - timedelta(seconds=1))
    got = await client.post(
        "/api/introductions/respond", json={"token": expired, "decision": "accept"}
    )
    assert got.status_code == 400 and got.json()["error"]["code"] == "token_expired"
    row = await db.get(Introduction, uuid.UUID(intro_id))
    assert row is not None and row.status == "requested"


# --- who can be requested -----------------------------------------------------------


async def test_hidden_blocked_working_there_and_not_shortlisted(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db, people=5)
    a, b, c, d, _e = w.people
    await people_service.set_visibility(db, a.profile_id, ProfileVisibility.HIDDEN)
    await people_service.add_block(db, b.profile_id, "acme.com")
    await db.execute(
        text("UPDATE profiles SET current_company = 'ACME' WHERE id = :i"), {"i": c.profile_id}
    )
    await db.execute(
        text("UPDATE profiles SET contact_email = 'x@eu.acme.com' WHERE id = :i"),
        {"i": d.profile_id},
    )
    # e is dropped from the current shortlist (a newer one without them).
    db.add(
        Shortlist(
            role_id=w.role_id,
            entries=[a.match_id, b.match_id, c.match_id, d.match_id],
            status="done",
        )
    )
    await db.commit()
    for i in range(4):
        got = await _request(client, w, i)
        assert got.status_code == 404 and got.json()["error"]["code"] == "not_available", i
    got = await _request(client, w, 4)
    assert got.status_code == 404 and got.json()["error"]["code"] == "not_shortlisted"
    assert outbox.sent == []


@pytest.mark.parametrize(
    ("env", "code"),
    [
        ("INTRO_MAX_OPEN_PER_ROLE", "limit_open_per_role"),
        ("INTRO_MAX_OPEN_PER_ORG", "limit_open_per_org"),
    ],
)
async def test_open_request_caps(
    db: AsyncSession,
    client: httpx.AsyncClient,
    outbox: ConsoleEmailSender,
    monkeypatch: pytest.MonkeyPatch,
    env: str,
    code: str,
) -> None:
    monkeypatch.setenv(env, "2")
    w = await make_world(db)
    await db.commit()
    assert (await _request(client, w, 0)).status_code == 201
    assert (await _request(client, w, 1)).status_code == 201
    third = await _request(client, w, 2)
    assert third.status_code == 429 and third.json()["error"]["code"] == code
    # A decision frees a slot.
    first = (await client.get(BASE, params={"role_id": str(w.role_id)},
                              headers=as_(w.member_email))).json()[-1]["id"]  # fmt: skip
    await client.post(f"/api/introductions/{first}/accept", headers=as_(w.people[0].email))
    assert (await _request(client, w, 2)).status_code == 201


async def test_open_cap_counts_every_role_of_the_org(
    db: AsyncSession,
    client: httpx.AsyncClient,
    outbox: ConsoleEmailSender,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTRO_MAX_OPEN_PER_ORG", "1")
    w = await make_world(db)
    other = Role(organization_id=w.org_id, title="SRE", raw_description="x", status="open")
    db.add(other)
    await db.flush()
    db.add(Shortlist(role_id=other.id, entries=[w.people[1].match_id], status="done"))
    await db.commit()
    assert (await _request(client, w, 0)).status_code == 201
    got = await client.post(
        BASE,
        json={"role_id": str(other.id), "profile_id": str(w.people[1].profile_id)},
        headers=as_(w.member_email),
    )
    assert got.status_code == 429 and got.json()["error"]["code"] == "limit_open_per_org"


async def test_per_person_cap_in_90_days(
    db: AsyncSession,
    client: httpx.AsyncClient,
    outbox: ConsoleEmailSender,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTRO_MAX_PER_PERSON_PER_ORG", "1")
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    intro_id = (await _request(client, w)).json()["id"]
    await client.post(f"/api/introductions/{intro_id}/decline", json={}, headers=as_(p.email))
    await client.post(f"/api/introductions/{intro_id}/show-again", headers=as_(p.email))
    got = await _request(client, w)
    assert got.status_code == 429 and got.json()["error"]["code"] == "limit_per_person"
    # Outside the window it is allowed again.
    await db.execute(update(Introduction).values(created_at=datetime.now(UTC) - timedelta(days=91)))
    await db.commit()
    assert (await _request(client, w)).status_code == 201


# --- withdrawal ---------------------------------------------------------------------


async def test_hide_withdraws_an_open_request(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    intro_id = (await _request(client, w)).json()["id"]
    await people_service.set_visibility(db, p.profile_id, ProfileVisibility.HIDDEN)
    await db.commit()

    assert (await client.get(f"{BASE}/{intro_id}", headers=as_(w.member_email))).status_code == 404
    listed = await client.get(BASE, params={"role_id": str(w.role_id)}, headers=as_(w.member_email))
    assert listed.json() == []
    assert (await client.get("/api/introductions", headers=as_(p.email))).json() == []
    late = await client.post(f"/api/introductions/{intro_id}/accept", headers=as_(p.email))
    assert late.status_code == 404
    row = await db.get(Introduction, intro_id)
    await db.refresh(row)
    assert row is not None and row.withdrawn_reason == "hidden" and row.status == "expired"

    # Showing the profile again does not bring the withdrawn request back,
    # but the company may ask again.
    await people_service.set_visibility(db, p.profile_id, ProfileVisibility.VISIBLE)
    await db.commit()
    assert (await _request(client, w)).status_code == 201


async def test_block_withdraws_at_once_and_the_periodic_task_finds_nothing_left(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    await _request(client, w)
    await people_service.add_block(db, p.profile_id, "acme.com")
    await db.commit()

    from app.companies.intros.tasks import run_expiry

    # P3-S8: ``people`` withdraws the request when the block is added.
    assert await run_expiry() == {"expired": 0, "withdrawn": 0}
    listed = await client.get(BASE, params={"role_id": str(w.role_id)}, headers=as_(w.member_email))
    assert listed.json() == []


async def test_an_accepted_introduction_hides_the_profile_after_a_hide(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    intro_id = (await _request(client, w)).json()["id"]
    await client.post(f"/api/introductions/{intro_id}/accept", headers=as_(p.email))
    await people_service.set_visibility(db, p.profile_id, ProfileVisibility.HIDDEN)
    await db.commit()
    read = (await client.get(f"{BASE}/{intro_id}", headers=as_(w.member_email))).json()
    assert read["status"] == "accepted" and read["profile"] is None
    assert read["contact"]["email"] == p.contact_email  # already sent to them by email


async def test_account_deletion_withdraws_open_and_anonymises_accepted(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    from app.core.account import build_export, delete_account

    w = await make_world(db)
    p, q = w.people[0], w.people[1]
    await db.commit()
    accepted_id = (await _request(client, w, 0)).json()["id"]
    await client.post(f"/api/introductions/{accepted_id}/accept", headers=as_(p.email))
    open_id = (await _request(client, w, 1)).json()["id"]

    exported = await build_export(db, p.user_id)
    assert [i["id"] for i in exported["introductions"]] == [accepted_id]
    await db.rollback()

    assert await delete_account(db, p.user_id) is True
    assert await delete_account(db, q.user_id) is True

    kept = await db.get(Introduction, accepted_id)
    assert kept is not None
    await db.refresh(kept)
    assert (kept.profile_id, kept.match_id, kept.note, kept.status) == (
        None, None, None, "accepted"
    )  # fmt: skip
    assert kept.introduced_at is not None and kept.role_id == w.role_id
    assert await db.get(Introduction, open_id) is None

    read = await client.get(f"{BASE}/{accepted_id}", headers=as_(w.member_email))
    assert read.status_code == 200
    body = read.json()
    assert body["profile"] is None and body["contact"] is None and body["status"] == "accepted"
    assert p.contact_email not in read.text
    assert (await client.get(f"{BASE}/{open_id}", headers=as_(w.member_email))).status_code == 404


async def test_member_deletion_keeps_requests_without_author(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    from app.core.account import delete_account
    from app.core.users import find_user_id_by_email

    w = await make_world(db)
    await db.commit()
    intro_id = (await _request(client, w)).json()["id"]
    member = await find_user_id_by_email(db, w.member_email)
    assert member is not None
    assert await delete_account(db, member)
    row = await db.get(Introduction, intro_id)
    assert row is not None
    await db.refresh(row)
    assert row.requested_by is None


# --- isolation and membership -------------------------------------------------------


async def test_cross_organization_isolation(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    other = await make_world(db, name="Globex", domain="globex.com", people=1)
    await db.commit()
    intro_id = (await _request(client, w)).json()["id"]
    await client.post(f"/api/introductions/{intro_id}/accept", headers=as_(w.people[0].email))

    spy = as_(other.member_email)
    assert (await client.get(f"{BASE}/{intro_id}", headers=spy)).status_code == 404
    listed = await client.get(BASE, params={"role_id": str(w.role_id)}, headers=spy)
    assert listed.status_code == 404
    stolen = await client.post(
        BASE,
        json={"role_id": str(w.role_id), "profile_id": str(w.people[1].profile_id)},
        headers=spy,
    )
    assert stolen.status_code == 404
    # A person on the other org's shortlist cannot be requested on our role.
    mixed = await client.post(
        BASE,
        json={"role_id": str(w.role_id), "profile_id": str(other.people[0].profile_id)},
        headers=as_(w.member_email),
    )
    assert mixed.status_code == 404


async def test_candidate_cannot_touch_someone_elses(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    await db.commit()
    intro_id = (await _request(client, w)).json()["id"]
    other = as_(w.people[1].email)
    assert (await client.get(f"/api/introductions/{intro_id}", headers=other)).status_code == 404
    got = await client.post(f"/api/introductions/{intro_id}/accept", headers=other)
    assert got.status_code == 404
    assert (await client.get("/api/introductions", headers=other)).json() == []
    assert (await client.get("/api/introductions")).status_code == 401
    # A candidate is not a company member.
    assert (await client.get(f"{BASE}/{intro_id}", headers=other)).status_code == 404


async def test_pending_organization_and_non_members(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    await make_org(db, "Initech", "initech.com", "bill@initech.com", access="pending")
    await db.commit()
    got = await client.get(
        BASE,
        params={"role_id": "00000000-0000-0000-0000-000000000000"},
        headers=as_("bill@initech.com"),
    )
    assert got.status_code == 403 and got.json()["error"]["code"] == "organization_pending"
    nobody = await client.post(BASE, json={}, headers=as_("stranger@x.test"))
    assert nobody.status_code in (404, 422)


async def test_closed_role_cannot_request(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    await db.execute(update(Role).where(Role.id == w.role_id).values(status="closed"))
    await db.commit()
    got = await _request(client, w)
    assert got.status_code == 409 and got.json()["error"]["code"] == "role_closed"
    assert (await db.scalar(select(Introduction.id))) is None
