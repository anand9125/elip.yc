from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.delivery.tailoring import drafts
from app.delivery.tailoring.drafting import PURPOSE
from tests.delivery.tailoring.helpers import honest_draft
from tests.delivery.tailoring.test_service import ids

ASHA = {"X-Dev-User": "asha.rao@example.com"}
KABIR = {"X-Dev-User": "kabir.malhotra@example.com"}
API = "/api/delivery"


async def _draft(client: httpx.AsyncClient, seeded: AsyncSession) -> str:
    llm.fake_llm.on_structured(PURPOSE, honest_draft())
    _, job_id = await ids(seeded)
    response = await client.post(
        f"{API}/tailored-resumes", headers=ASHA, json={"job_id": str(job_id)}
    )
    assert response.status_code == 202, response.text
    draft_id = response.json()["id"]
    import uuid

    await drafts.run_draft(uuid.UUID(draft_id))
    return draft_id


async def test_the_owner_runs_the_whole_flow(
    client: httpx.AsyncClient, seeded: AsyncSession
) -> None:
    draft_id = await _draft(client, seeded)
    url = f"{API}/tailored-resumes/{draft_id}"
    body = (await client.get(url, headers=ASHA)).json()
    assert body["draft_status"] == "done" and len(body["edits"]) == 3
    decided = await client.put(f"{url}/edits/0", headers=ASHA, json={"accept": True})
    assert decided.json()["edits"][0]["accepted"] is True
    assert (await client.get(f"{url}/file", headers=ASHA)).status_code == 404
    approved = await client.post(f"{url}/approve", headers=ASHA)
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    pdf = await client.get(f"{url}/file", headers=ASHA)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert pdf.headers["content-type"] == "application/pdf"
    assert (await client.post(f"{url}/reject", headers=ASHA)).status_code == 409
    applied = await client.post(
        f"{API}/applications", headers=ASHA, json={"tailored_resume_id": draft_id}
    )
    assert applied.status_code == 201 and applied.json()["channel"] == "external"


async def test_another_user_cannot_read_or_decide(
    client: httpx.AsyncClient, seeded: AsyncSession
) -> None:
    draft_id = await _draft(client, seeded)
    url = f"{API}/tailored-resumes/{draft_id}"
    attempts = [
        ("GET", url, None),
        ("PUT", f"{url}/edits/0", {"accept": True}),
        ("POST", f"{url}/approve", None),
        ("POST", f"{url}/reject", None),
        ("GET", f"{url}/file", None),
        ("POST", f"{API}/applications", {"tailored_resume_id": draft_id}),
    ]
    for method, path, body in attempts:
        response = await client.request(method, path, headers=KABIR, json=body)
        assert response.status_code == 404, (method, path, response.text)
        unsigned = await client.request(method, path, json=body)
        assert unsigned.status_code == 401
    after = (await client.get(url, headers=ASHA)).json()
    assert after["status"] == "draft" and all(e["accepted"] is None for e in after["edits"])


async def test_a_user_without_a_profile_cannot_start(
    client: httpx.AsyncClient, seeded: AsyncSession
) -> None:
    _, job_id = await ids(seeded)
    response = await client.post(
        f"{API}/tailored-resumes",
        headers={"X-Dev-User": "nobody@example.com"},
        json={"job_id": str(job_id)},
    )
    assert response.status_code == 404


async def test_the_lists_show_only_the_owners_rows(
    client: httpx.AsyncClient, seeded: AsyncSession
) -> None:
    draft_id = await _draft(client, seeded)
    listed = (await client.get(f"{API}/tailored-resumes", headers=ASHA)).json()["items"]
    assert [d["id"] for d in listed] == [draft_id]
    first = listed[0]
    assert first["job_title"] and first["company_name"]
    assert first["edit_count"] == 3 and first["applied"] is False
    assert (await client.get(f"{API}/applications", headers=ASHA)).json()["items"] == []

    await client.post(f"{API}/tailored-resumes/{draft_id}/approve", headers=ASHA)
    await client.post(f"{API}/applications", headers=ASHA, json={"tailored_resume_id": draft_id})
    listed = (await client.get(f"{API}/tailored-resumes", headers=ASHA)).json()["items"]
    assert listed[0]["applied"] is True and listed[0]["status"] == "approved"
    apps = (await client.get(f"{API}/applications", headers=ASHA)).json()["items"]
    assert len(apps) == 1 and apps[0]["tailored_resume_id"] == draft_id
    assert apps[0]["job_title"] == first["job_title"]

    assert (await client.get(f"{API}/tailored-resumes", headers=KABIR)).json()["items"] == []
    assert (await client.get(f"{API}/applications", headers=KABIR)).json()["items"] == []
    assert (await client.get(f"{API}/tailored-resumes")).status_code == 401
