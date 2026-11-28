"""Every state transition, the contact gate in every state, and the emails."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.intros import service
from app.companies.models import Introduction
from app.core.email import ConsoleEmailSender
from app.delivery.models import Notification
from tests.companies.intros.conftest import PHONE, Person, World, as_, make_world

BASE = "/api/companies/introductions"


def contact_strings(p: Person, n_name: str) -> list[str]:
    return [p.contact_email, p.email, PHONE, n_name]


def assert_no_contact(payload: object, p: Person, name: str) -> None:
    blob = json.dumps(payload)
    for secret in contact_strings(p, name):
        assert secret not in blob, f"{secret!r} leaked in {blob}"
    assert "contact_email" not in blob and '"phone"' not in blob.replace('"phone": null', "")


async def _request(client: httpx.AsyncClient, w: World, p: Person, note: str | None = None):
    return await client.post(
        BASE,
        json={"role_id": str(w.role_id), "profile_id": str(p.profile_id), "note": note},
        headers=as_(w.member_email),
    )


async def _name(db: AsyncSession, p: Person) -> str:
    return str(
        await db.scalar(text("SELECT full_name FROM profiles WHERE id = :i"), {"i": p.profile_id})
    )


async def test_request_tells_the_person_and_hides_contact(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()

    got = await _request(client, w, p, note="We loved your ledger work.")
    assert got.status_code == 201, got.text
    body = got.json()
    assert body["status"] == "requested" and body["contact"] is None
    assert body["profile"]["headline"] == "Backend engineer, payments"
    assert_no_contact(body, p, await _name(db, p))

    # In-app notification for the person, with company, role, reasons, appeal, note.
    note = await db.scalar(select(Notification).where(Notification.user_id == p.user_id))
    assert note is not None and note.kind == "introduction_requested"
    assert note.payload["company"] == "Acme"
    assert note.payload["role_title"] == "Senior Backend Engineer"
    assert "Built payment APIs for six years" in note.payload["reasons"]
    assert note.payload["appeal"] == "A new ledger built from scratch."
    assert note.payload["note"] == "We loved your ledger work."

    [mail] = outbox.sent
    assert mail.to == p.email
    for want in (
        "Acme would like to be introduced",
        "Senior Backend Engineer",
        "Built payment APIs for six years",
        "Has run Postgres at scale",
        "A new ledger built from scratch.",
        "We loved your ledger work.",
        "/introductions/respond?token=",
        "action=accept",
        "action=decline",
    ):
        assert want in mail.text, want
    assert "[profile:" not in mail.text

    # The company can list it by role; the list is gated the same way.
    listed = await client.get(BASE, params={"role_id": str(w.role_id)}, headers=as_(w.member_email))
    assert listed.status_code == 200 and len(listed.json()) == 1
    assert_no_contact(listed.json(), p, await _name(db, p))

    # One open request per pair.
    again = await _request(client, w, p)
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_requested"


async def test_accept_gives_contact_and_sends_two_emails(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    intro_id = (await _request(client, w, p)).json()["id"]
    outbox.sent.clear()

    mine = await client.get("/api/introductions", headers=as_(p.email))
    assert [i["id"] for i in mine.json()] == [intro_id]
    assert mine.json()[0]["company"] == "Acme"

    ok = await client.post(f"/api/introductions/{intro_id}/accept", headers=as_(p.email))
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "accepted" and ok.json()["introduced_at"]

    to_person, to_company = outbox.sent
    assert to_person.to == p.email and "You and Acme are introduced" in to_person.subject
    assert "meera@acme.com" in to_person.text
    assert to_company.to == w.member_email
    for want in (p.contact_email, PHONE, await _name(db, p), "Introduction date:"):
        assert want in to_company.text

    read = await client.get(f"{BASE}/{intro_id}", headers=as_(w.member_email))
    body = read.json()
    assert body["status"] == "accepted"
    assert body["contact"] == {
        "name": await _name(db, p), "email": p.contact_email, "phone": PHONE
    }  # fmt: skip

    # Decided: it cannot change.
    for action in ("accept", "decline"):
        again = await client.post(
            f"/api/introductions/{intro_id}/{action}", json={}, headers=as_(p.email)
        )
        assert again.status_code == 409 and again.json()["error"]["code"] == "already_decided"
    row = await db.get(Introduction, intro_id)
    await db.refresh(row)
    assert row is not None and row.introduced_at is not None and row.status == "accepted"


async def test_decline_reason_never_reaches_the_company(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    intro_id = (await _request(client, w, p)).json()["id"]
    reason = "SECRET-REASON: I am interviewing at their rival"
    got = await client.post(
        f"/api/introductions/{intro_id}/decline", json={"reason": reason}, headers=as_(p.email)
    )
    assert got.status_code == 200 and got.json()["decline_reason"] == reason

    read = await client.get(f"{BASE}/{intro_id}", headers=as_(w.member_email))
    listed = await client.get(BASE, params={"role_id": str(w.role_id)}, headers=as_(w.member_email))
    assert read.json()["status"] == "declined" and read.json()["contact"] is None
    for payload in (read.json(), listed.json()):
        assert "SECRET-REASON" not in json.dumps(payload)
        assert_no_contact(payload, p, await _name(db, p))
    member_notes = (
        await db.scalars(select(Notification).where(Notification.user_id != p.user_id))
    ).all()
    assert member_notes and all("SECRET-REASON" not in json.dumps(n.payload) for n in member_notes)
    audit = await db.scalars(text("SELECT after::text FROM audit_log"))
    assert all("SECRET-REASON" not in (a or "") for a in audit)
    assert all("SECRET-REASON" not in m.text for m in outbox.sent)
    assert len(outbox.sent) == 1  # only the request; nobody is emailed a decline


async def test_expiry_task_and_no_reply(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    p, q = w.people[0], w.people[1]
    await db.commit()
    first = (await _request(client, w, p)).json()["id"]
    second = (await _request(client, w, q)).json()["id"]
    await db.execute(
        update(Introduction)
        .where(Introduction.id == second)
        .values(expires_at=datetime.now(UTC) + timedelta(days=30))
    )
    await db.commit()

    from app.companies.intros.tasks import run_expiry

    later = datetime.now(UTC) + timedelta(days=15)
    assert await run_expiry(later) == {"expired": 1, "withdrawn": 0}
    assert await run_expiry(later) == {"expired": 0, "withdrawn": 0}  # idempotent

    read = await client.get(f"{BASE}/{first}", headers=as_(w.member_email))
    assert read.json()["status"] == "no_reply" and read.json()["contact"] is None
    assert_no_contact(read.json(), p, await _name(db, p))
    late = await client.post(f"/api/introductions/{first}/accept", headers=as_(p.email))
    assert late.status_code == 409 and late.json()["error"]["code"] == "expired"
    assert (await client.get(f"{BASE}/{second}", headers=as_(w.member_email))).json()[
        "status"
    ] == "requested"


async def test_lazy_expiry_on_read(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    intro_id = (await _request(client, w, p)).json()["id"]
    await db.execute(
        update(Introduction)
        .where(Introduction.id == intro_id)
        .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    await db.commit()
    mine = await client.get(f"/api/introductions/{intro_id}", headers=as_(p.email))
    assert mine.json()["status"] == "expired"


async def test_gate_scan_every_state(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    """No company-side response holds contact details before acceptance."""
    w = await make_world(db, people=4)
    a, b, c, d = w.people
    await db.commit()
    ids = {}
    for person in (a, b, c, d):
        ids[person.profile_id] = (await _request(client, w, person)).json()["id"]
    await client.post(f"/api/introductions/{ids[b.profile_id]}/decline", json={},
                      headers=as_(b.email))  # fmt: skip
    await client.post(f"/api/introductions/{ids[d.profile_id]}/accept", headers=as_(d.email))
    await db.execute(
        update(Introduction)
        .where(Introduction.id == ids[c.profile_id])
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db.commit()

    states = {}
    for person in (a, b, c, d):
        got = await client.get(f"{BASE}/{ids[person.profile_id]}", headers=as_(w.member_email))
        states[person.profile_id] = got.json()["status"]
        if person is d:
            assert got.json()["contact"]["email"] == d.contact_email
        else:
            assert got.json()["contact"] is None
            assert_no_contact(got.json(), person, await _name(db, person))
    assert [states[x.profile_id] for x in (a, b, c, d)] == [
        "requested", "declined", "no_reply", "accepted"
    ]  # fmt: skip
    listed = (
        await client.get(BASE, params={"role_id": str(w.role_id)}, headers=as_(w.member_email))
    ).json()
    for item in listed:
        if item["status"] != "accepted":
            person = next(x for x in (a, b, c) if str(x.profile_id) == item["profile_id"])
            assert_no_contact(item, person, await _name(db, person))
    # Accepted contact appears exactly once in the list: on the accepted row.
    assert json.dumps(listed).count(d.contact_email) == 1


async def test_not_shown_again_until_they_ask(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    p = w.people[0]
    await db.commit()
    intro_id = (await _request(client, w, p)).json()["id"]
    await client.post(f"/api/introductions/{intro_id}/decline", json={}, headers=as_(p.email))
    assert await service.excluded_profile_ids(db, w.role_id) == {p.profile_id}
    blocked = await _request(client, w, p)
    assert blocked.status_code == 404 and blocked.json()["error"]["code"] == "not_available"

    asked = await client.post(f"/api/introductions/{intro_id}/show-again", headers=as_(p.email))
    assert asked.status_code == 200 and asked.json()["show_again_requested"] is True
    await db.commit()
    assert await service.excluded_profile_ids(db, w.role_id) == set()
    assert (await _request(client, w, p)).status_code == 201
