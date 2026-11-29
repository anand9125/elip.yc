from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.llm.models import LlmCall
from app.people import resumes
from app.people.extract import MAX_RESUME_BYTES
from app.people.models import Preference, Profile
from app.people.parsing import PURPOSE
from tests.people.helpers import expected, raw_from_profile, resume_bytes
from tests.people.test_extract import blank_pdf

ALICE = {"X-Dev-User": "alice@example.com"}
BOB = {"X-Dev-User": "bob@example.com"}
API = "/api/people"
PREF = {
    "kind": "preference",
    "dimension": "work_mode",
    "operator": "in",
    "value": ["remote"],
    "weight": 0.5,
    "statement": "Remote please",
}


async def upload(
    client: httpx.AsyncClient, headers: dict[str, str], slug: str = "asha-rao"
) -> httpx.Response:
    data, name = resume_bytes(slug)
    return await client.post(
        f"{API}/resumes", headers=headers, files={"file": (name, data, "application/octet-stream")}
    )


async def parsed_profile(client: httpx.AsyncClient, headers: dict[str, str], slug: str) -> dict:
    """Upload, run the parse task inline, and return the profile JSON."""
    llm.fake_llm.on_structured(PURPOSE, raw_from_profile(expected(slug)))
    response = await upload(client, headers, slug)
    assert response.status_code == 202, response.text
    resume_id = uuid.UUID(response.json()["resume"]["id"])
    await resumes.run_parse(resume_id)
    profile = await client.get(f"{API}/profile", headers=headers)
    assert profile.status_code == 200
    return profile.json()


async def test_unsigned_requests_get_401(client: httpx.AsyncClient) -> None:
    for method, path in [
        ("GET", "/profile"),
        ("GET", "/resumes"),
        ("POST", "/resumes"),
        ("PUT", "/profile"),
    ]:
        assert (await client.request(method, f"{API}{path}")).status_code == 401


async def test_upload_parse_and_read(client: httpx.AsyncClient, db: AsyncSession) -> None:
    llm.fake_llm.on_structured(PURPOSE, raw_from_profile(expected("asha-rao")))
    response = await upload(client, ALICE)
    assert response.status_code == 202
    body = response.json()
    assert body["duplicate"] is False
    assert body["resume"]["parse_status"] == "pending"
    assert body["resume"]["content_type"] == "application/pdf"
    resume_id = body["resume"]["id"]

    # The parse task was enqueued in the same transaction.
    jobs = await db.scalar(
        text(
            "SELECT count(*) FROM procrastinate_jobs "
            "WHERE task_name = 'people.parse_resume' AND args->>'resume_id' = :rid"
        ),
        {"rid": resume_id},
    )
    assert jobs == 1

    assert await resumes.run_parse(uuid.UUID(resume_id)) == "done"
    status = (await client.get(f"{API}/resumes/{resume_id}", headers=ALICE)).json()
    assert status["parse_status"] == "done"
    assert status["parsed"]["experiences"][0]["company"] == "Northwind Payments"
    assert status["grounding_drops"] == []

    profile = (await client.get(f"{API}/profile", headers=ALICE)).json()
    assert profile["current_company"] == "Northwind Payments"
    assert profile["contact"]["email"] == "asha.rao@example.com"
    assert profile["content_hash"]
    row = await db.get(Profile, uuid.UUID(profile["id"]))
    assert row is not None and row.embedding is not None  # embedded after the parse

    # Running the task again does nothing (idempotent): still one LLM call.
    assert await resumes.run_parse(uuid.UUID(resume_id)) == "done"
    calls = await db.scalar(select(func.count()).where(LlmCall.purpose == PURPOSE))
    assert calls == 1


async def test_same_file_twice_is_not_parsed_twice(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    await parsed_profile(client, ALICE, "asha-rao")
    again = await upload(client, ALICE)
    assert again.status_code == 202
    assert again.json()["duplicate"] is True
    assert again.json()["resume"]["parse_status"] == "done"
    listing = (await client.get(f"{API}/resumes", headers=ALICE)).json()
    assert len(listing["items"]) == 1
    calls = await db.scalar(select(func.count()).where(LlmCall.purpose == PURPOSE))
    assert calls == 1


async def test_new_resume_becomes_primary_and_rebuilds_profile(client: httpx.AsyncClient) -> None:
    await parsed_profile(client, ALICE, "asha-rao")
    profile = await parsed_profile(client, ALICE, "wei-tan")
    assert profile["current_company"] == expected("wei-tan").current_company
    items = (await client.get(f"{API}/resumes", headers=ALICE)).json()["items"]
    assert [r["is_primary"] for r in items] == [True, False]


async def test_upload_errors(client: httpx.AsyncClient) -> None:
    scan = await client.post(
        f"{API}/resumes",
        headers=ALICE,
        files={"file": ("scan.pdf", blank_pdf(), "application/pdf")},
    )
    assert scan.status_code == 422
    assert scan.json()["error"]["code"] == "resume_has_no_text"
    text = await client.post(
        f"{API}/resumes", headers=ALICE, files={"file": ("cv.txt", b"plain " * 100, "text/plain")}
    )
    assert text.status_code == 415
    big = await client.post(
        f"{API}/resumes",
        headers=ALICE,
        files={"file": ("big.pdf", b"%PDF-" + b"0" * MAX_RESUME_BYTES, "application/pdf")},
    )
    assert big.status_code == 413
    # Nothing was stored for the failed uploads.
    assert (await client.get(f"{API}/resumes", headers=ALICE)).json()["items"] == []


async def test_failed_parse_reports_status(client: httpx.AsyncClient) -> None:
    def broken(_messages: object) -> dict:
        return {"not": "a resume"}

    llm.fake_llm.on_structured(PURPOSE, broken)
    response = await upload(client, ALICE)
    resume_id = response.json()["resume"]["id"]
    assert await resumes.run_parse(uuid.UUID(resume_id)) == "failed"
    status = (await client.get(f"{API}/resumes/{resume_id}", headers=ALICE)).json()
    assert status["parse_status"] == "failed"
    assert status["parse_error"]
    # Uploading the same file again retries a failed parse.
    again = (await upload(client, ALICE)).json()
    assert again["duplicate"] is True and again["resume"]["parse_status"] == "pending"


async def test_owner_edits_profile_and_hash_changes(client: httpx.AsyncClient) -> None:
    profile = await parsed_profile(client, ALICE, "asha-rao")
    data = expected("asha-rao").model_dump(mode="json")
    data["headline"] = "Backend engineer, open to platform roles"
    saved = await client.put(f"{API}/profiles/{profile['id']}", headers=ALICE, json=data)
    assert saved.status_code == 200
    assert saved.json()["headline"] == data["headline"]
    assert saved.json()["content_hash"] != profile["content_hash"]

    bad = dict(data, years_experience=-3)
    assert (
        await client.put(f"{API}/profiles/{profile['id']}", headers=ALICE, json=bad)
    ).status_code == 422


async def test_profile_without_resume(client: httpx.AsyncClient) -> None:
    assert (await client.get(f"{API}/profile", headers=BOB)).status_code == 404
    # L4: the web asks with optional=true and gets 204, not an error.
    none = await client.get(f"{API}/profile", params={"optional": "true"}, headers=BOB)
    assert none.status_code == 204 and none.content == b""
    data = expected("wei-tan").model_dump(mode="json")
    saved = await client.put(f"{API}/profile", headers=BOB, json=data)
    assert saved.status_code == 200
    assert (await client.get(f"{API}/profile", headers=BOB)).json()["id"] == saved.json()["id"]
    got = await client.get(f"{API}/profile", params={"optional": "true"}, headers=BOB)
    assert got.json()["id"] == saved.json()["id"]


async def test_preferences_api_never_overwrites(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    pid = (await parsed_profile(client, ALICE, "asha-rao"))["id"]
    base = f"{API}/profiles/{pid}/preferences"
    created = await client.post(base, headers=ALICE, json=PREF)
    assert created.status_code == 201
    old_id = created.json()["id"]
    changed = await client.put(
        f"{base}/{old_id}", headers=ALICE, json=dict(PREF, value=["remote", "hybrid"])
    )
    assert changed.status_code == 200
    new_id = changed.json()["id"]
    assert new_id != old_id

    active = (await client.get(base, headers=ALICE)).json()["items"]
    assert [p["id"] for p in active] == [new_id]
    history = (await client.get(f"{base}?include_closed=true", headers=ALICE)).json()["items"]
    old = next(p for p in history if p["id"] == old_id)
    assert old["active"] is False and old["superseded_by"] == new_id
    assert old["value"] == ["remote"]

    assert (await client.put(f"{base}/{old_id}", headers=ALICE, json=PREF)).status_code == 409
    closed = await client.delete(f"{base}/{new_id}", headers=ALICE)
    assert closed.status_code == 200 and closed.json()["active"] is False
    assert (await client.get(base, headers=ALICE)).json()["items"] == []
    assert await db.scalar(select(func.count()).select_from(Preference)) == 2

    invalid = await client.post(base, headers=ALICE, json=dict(PREF, value=["moon"]))
    assert invalid.status_code == 422


async def test_visibility_and_blocks_api(client: httpx.AsyncClient) -> None:
    pid = (await parsed_profile(client, ALICE, "asha-rao"))["id"]
    hidden = await client.put(
        f"{API}/profiles/{pid}/visibility", headers=ALICE, json={"visibility": "hidden"}
    )
    assert hidden.json()["visibility"] == "hidden"
    added = await client.post(
        f"{API}/profiles/{pid}/blocks", headers=ALICE, json={"domain": "https://www.Acme.com/"}
    )
    assert added.status_code == 201 and added.json()["domains"] == ["acme.com"]
    bad = await client.post(f"{API}/profiles/{pid}/blocks", headers=ALICE, json={"domain": "acme"})
    assert bad.status_code == 400
    assert (await client.get(f"{API}/profiles/{pid}/blocks", headers=ALICE)).json() == {
        "domains": ["acme.com"]
    }
    removed = await client.delete(f"{API}/profiles/{pid}/blocks/acme.com", headers=ALICE)
    assert removed.json()["domains"] == []
    missing = await client.delete(f"{API}/profiles/{pid}/blocks/acme.com", headers=ALICE)
    assert missing.status_code == 404


# --- one user cannot read or change another user's data ---------------------------


@pytest.fixture
async def alices(client: httpx.AsyncClient) -> dict[str, str]:
    profile = await parsed_profile(client, ALICE, "asha-rao")
    resume_id = (await client.get(f"{API}/resumes", headers=ALICE)).json()["items"][0]["id"]
    pref = await client.post(
        f"{API}/profiles/{profile['id']}/preferences", headers=ALICE, json=PREF
    )
    await client.post(
        f"{API}/profiles/{profile['id']}/blocks", headers=ALICE, json={"domain": "acme.com"}
    )
    # Bob has his own profile, so a 404 is not just "Bob has nothing".
    await parsed_profile(client, BOB, "wei-tan")
    return {"profile": profile["id"], "resume": resume_id, "pref": pref.json()["id"]}


def _cross_user_requests(ids: dict[str, str]) -> list[tuple[str, str, dict | None]]:
    p, r, f = ids["profile"], ids["resume"], ids["pref"]
    profile_body = expected("wei-tan").model_dump(mode="json")
    return [
        ("GET", f"/resumes/{r}", None),
        ("GET", f"/profiles/{p}", None),
        ("PUT", f"/profiles/{p}", profile_body),
        ("PUT", f"/profiles/{p}/visibility", {"visibility": "hidden"}),
        ("GET", f"/profiles/{p}/blocks", None),
        ("POST", f"/profiles/{p}/blocks", {"domain": "evil.com"}),
        ("DELETE", f"/profiles/{p}/blocks/acme.com", None),
        ("GET", f"/profiles/{p}/preferences", None),
        ("POST", f"/profiles/{p}/preferences", PREF),
        ("PUT", f"/profiles/{p}/preferences/{f}", PREF),
        ("DELETE", f"/profiles/{p}/preferences/{f}", None),
    ]


async def test_another_user_gets_404_everywhere(
    client: httpx.AsyncClient, alices: dict[str, str]
) -> None:
    for method, path, body in _cross_user_requests(alices):
        response = await client.request(method, f"{API}{path}", headers=BOB, json=body)
        assert response.status_code == 404, (method, path, response.text)


async def test_bob_cannot_use_his_profile_id_with_alices_preference(
    client: httpx.AsyncClient, alices: dict[str, str]
) -> None:
    bob_pid = (await client.get(f"{API}/profile", headers=BOB)).json()["id"]
    for method in ("PUT", "DELETE"):
        response = await client.request(
            method,
            f"{API}/profiles/{bob_pid}/preferences/{alices['pref']}",
            headers=BOB,
            json=PREF if method == "PUT" else None,
        )
        assert response.status_code == 404


async def test_alices_data_is_unchanged_after_bobs_attempts(
    client: httpx.AsyncClient, alices: dict[str, str]
) -> None:
    before = (await client.get(f"{API}/profile", headers=ALICE)).json()
    for method, path, body in _cross_user_requests(alices):
        await client.request(method, f"{API}{path}", headers=BOB, json=body)
    after = (await client.get(f"{API}/profile", headers=ALICE)).json()
    assert after == before
    prefs = (
        await client.get(f"{API}/profiles/{alices['profile']}/preferences", headers=ALICE)
    ).json()
    assert [p["id"] for p in prefs["items"]] == [alices["pref"]]
    blocks = (await client.get(f"{API}/profiles/{alices['profile']}/blocks", headers=ALICE)).json()
    assert blocks["domains"] == ["acme.com"]
    bob_resumes = (await client.get(f"{API}/resumes", headers=BOB)).json()["items"]
    assert alices["resume"] not in {r["id"] for r in bob_resumes}


async def test_saving_a_profile_names_an_unnamed_account(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    from app.core.auth_models import User

    body = {"contact": {"full_name": "Alice Example"}, "headline": "Engineer"}
    assert (await client.get("/api/auth/session", headers=ALICE)).status_code == 200
    await db.execute(text("UPDATE users SET name = NULL WHERE email = 'alice@example.com'"))
    await db.commit()
    assert (await client.put("/api/people/profile", headers=ALICE, json=body)).status_code == 200
    db.expire_all()
    name = await db.scalar(select(User.name).where(User.email == "alice@example.com"))
    assert name == "Alice Example"
    # A name the account already has is kept.
    body["contact"] = {"full_name": "Someone Else"}
    await client.put("/api/people/profile", headers=ALICE, json=body)
    db.expire_all()
    assert (
        await db.scalar(select(User.name).where(User.email == "alice@example.com"))
        == "Alice Example"
    )
