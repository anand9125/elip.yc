"""Settings, unsubscribe and notification routes."""

from __future__ import annotations

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.delivery.digest.models import DigestSettings
from app.delivery.digest.tokens import make_token, read_token
from app.delivery.service import notify
from tests.delivery.digest.conftest import make_person


def _as(email: str) -> dict[str, str]:
    return {"X-Dev-User": email}


async def test_settings_read_change_and_ownership(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    _, pid = await make_person(db, "owner@x.test", "DE")
    await make_person(db, "other@x.test", "DE")
    await db.commit()
    url = f"/api/delivery/profiles/{pid}/digest/settings"

    got = await client.get(url, headers=_as("owner@x.test"))
    assert got.status_code == 200, got.text
    assert got.json() | {"next_due_at": None} == {
        "profile_id": str(pid), "enabled": True, "hour": 7, "timezone": "Europe/Berlin",
        "next_due_at": None,
    }  # fmt: skip

    changed = await client.patch(
        url,
        json={"hour": 9, "timezone": "Asia/Tokyo", "enabled": False},
        headers=_as("owner@x.test"),
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert (body["hour"], body["timezone"], body["enabled"]) == (9, "Asia/Tokyo", False)

    bad = await client.patch(url, json={"timezone": "Mars/Base"}, headers=_as("owner@x.test"))
    assert bad.status_code == 422
    assert (
        await client.patch(url, json={"hour": 24}, headers=_as("owner@x.test"))
    ).status_code == 422

    assert (await client.get(url, headers=_as("other@x.test"))).status_code == 404
    assert (
        await client.patch(url, json={"hour": 5}, headers=_as("other@x.test"))
    ).status_code == 404
    assert (await client.get(url)).status_code == 401


async def test_unsubscribe_without_sign_in_and_tampered_token_refused(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    _, pid = await make_person(db, "unsub@x.test", "IN")
    await db.commit()
    token = make_token(pid)
    assert read_token(token) == pid

    tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
    for bad in (tampered, "nonsense", f"{pid.hex}.", f"{'0' * 32}.{token.split('.')[1]}"):
        r = await client.get("/api/delivery/digest/unsubscribe", params={"token": bad})
        assert r.status_code == 400, bad
    db.expire_all()
    assert await db.scalar(select(DigestSettings).where(DigestSettings.profile_id == pid)) is None

    # L3: the link only opens a confirm page; the button POSTs.
    r = await client.get("/api/delivery/digest/unsubscribe", params={"token": token})
    assert r.status_code == 200 and "Stop the morning email" in r.text
    db.expire_all()
    assert await db.scalar(select(DigestSettings).where(DigestSettings.profile_id == pid)) is None
    r = await client.post(
        "/api/delivery/digest/unsubscribe", params={"token": token}, data={"confirm": "1"}
    )
    assert r.status_code == 200 and "not get the morning email" in r.text
    db.expire_all()
    row = await db.scalar(select(DigestSettings).where(DigestSettings.profile_id == pid))
    assert row is not None and row.enabled is False

    one_click = await client.post("/api/delivery/digest/unsubscribe", params={"token": token})
    assert one_click.status_code == 204


async def test_notifications_list_count_and_mark_read(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    me, _ = await make_person(db, "n@x.test")
    other, _ = await make_person(db, "m@x.test")
    first = await notify(db, me, "digest", {"message": "No matches today"})
    await notify(db, me, "digest", {"message": "2 new matches today"})
    theirs = await notify(db, other, "digest", {"message": "x"})
    await db.commit()

    listed = await client.get("/api/delivery/notifications", headers=_as("n@x.test"))
    assert listed.status_code == 200
    assert [n["payload"]["message"] for n in listed.json()] == [
        "2 new matches today", "No matches today",
    ]  # fmt: skip
    count = await client.get("/api/delivery/notifications/unread-count", headers=_as("n@x.test"))
    assert count.json() == {"unread": 2}

    r = await client.post(f"/api/delivery/notifications/{first}/read", headers=_as("n@x.test"))
    assert r.status_code == 204
    count = await client.get("/api/delivery/notifications/unread-count", headers=_as("n@x.test"))
    assert count.json() == {"unread": 1}
    unread = await client.get(
        "/api/delivery/notifications", params={"unread_only": True}, headers=_as("n@x.test")
    )
    assert len(unread.json()) == 1

    other_one = await client.post(
        f"/api/delivery/notifications/{theirs}/read", headers=_as("n@x.test")
    )
    assert other_one.status_code == 404
    all_read = await client.post("/api/delivery/notifications/read-all", headers=_as("n@x.test"))
    assert all_read.json() == {"marked": 1}
    page = await client.get(
        "/api/delivery/notifications", params={"limit": 1, "offset": 1}, headers=_as("n@x.test")
    )
    assert len(page.json()) == 1
