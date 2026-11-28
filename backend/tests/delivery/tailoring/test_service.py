from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.core.errors import ConflictError, NotFoundError
from app.delivery.models import TailoredResume
from app.delivery.tailoring import drafts, service
from app.delivery.tailoring.drafting import PURPOSE
from app.delivery.tailoring.grounding import norm
from app.delivery.tailoring.schemas import RawDraft
from app.jobs.models import Job
from app.people.models import Profile
from tests.delivery.tailoring.helpers import JOBS, honest_draft, mixed_draft
from tests.delivery.tailoring.test_render import pdf_text


async def ids(session: AsyncSession, job_index: int = 80) -> tuple[uuid.UUID, uuid.UUID]:
    profile_id = await session.scalar(select(Profile.id).where(Profile.full_name == "Asha Rao"))
    job_id = await session.scalar(
        select(Job.id).where(Job.external_id == JOBS[job_index]["external_id"])
    )
    assert profile_id and job_id
    return profile_id, job_id


async def drafted(session: AsyncSession, reply: RawDraft, job_index: int = 80) -> uuid.UUID:
    llm.fake_llm.on_structured(PURPOSE, reply)
    profile_id, job_id = await ids(session, job_index)
    view = await service.create_draft(session, profile_id=profile_id, job_id=job_id)
    assert view.draft_status == "pending" and view.edits == []
    await session.commit()
    await drafts.run_draft(view.id)
    session.expire_all()
    return view.id


async def test_create_enqueues_and_the_task_drafts(seeded: AsyncSession) -> None:
    draft_id = await drafted(seeded, mixed_draft())
    jobs = await seeded.scalar(
        text("SELECT count(*) FROM procrastinate_jobs WHERE task_name = 'delivery.tailor_resume'")
    )
    assert jobs == 1
    view = await service.get(seeded, draft_id)
    assert view.status == "draft" and view.draft_status == "done"
    assert len(view.edits) == 2 and len(view.dropped_edits) == 3
    assert all(e.accepted is None for e in view.edits)
    assert view.prompt_version == "draft.v1"
    await drafts.run_draft(draft_id)  # idempotent
    assert len((await service.get(seeded, draft_id)).edits) == 2


async def test_the_draft_sees_the_match_and_the_resume(seeded: AsyncSession) -> None:
    await drafted(seeded, honest_draft())
    request = llm.fake_llm.requests[-1]
    prompt = request.messages[1]["content"]
    assert "Senior Full Stack Software Developer" in prompt
    assert "[0.1] Designed an idempotent payment routing service" in prompt
    assert request.purpose == PURPOSE


async def test_decide_approve_and_the_pdf_matches(seeded: AsyncSession) -> None:
    draft_id = await drafted(seeded, honest_draft())
    await service.decide_edit(seeded, draft_id, 0, True)
    await service.decide_edit(seeded, draft_id, 1, True)
    await service.decide_edit(seeded, draft_id, 1, False)  # a later call overrides
    view = await service.approve(seeded, draft_id)
    await seeded.commit()
    assert view.status == "approved" and view.file_key and view.decided_at
    assert [e.accepted for e in view.edits] == [True, False, False]  # undecided -> rejected
    text_ = norm(pdf_text(await service.get_file(seeded, draft_id)))
    assert norm(view.edits[0].after) in text_
    assert norm(view.edits[1].before) in text_ and norm(view.edits[1].after) not in text_
    assert norm(view.edits[2].before) in text_  # skills order unchanged

    with pytest.raises(ConflictError):
        await service.decide_edit(seeded, draft_id, 0, False)
    with pytest.raises(ConflictError):
        await service.approve(seeded, draft_id)
    with pytest.raises(ConflictError):
        await service.reject(seeded, draft_id)


async def test_a_second_approved_draft_for_another_job(seeded: AsyncSession) -> None:
    draft_id = await drafted(seeded, honest_draft(), job_index=12)
    for index in range(3):
        await service.decide_edit(seeded, draft_id, index, True)
    view = await service.approve(seeded, draft_id)
    text_ = norm(pdf_text(await service.get_file(seeded, draft_id)))
    for edit in view.edits:
        assert norm(edit.after) in text_


async def test_reject_locks_the_draft(seeded: AsyncSession) -> None:
    draft_id = await drafted(seeded, honest_draft())
    assert (await service.reject(seeded, draft_id)).status == "rejected"
    with pytest.raises(ConflictError):
        await service.decide_edit(seeded, draft_id, 0, True)
    with pytest.raises(NotFoundError):
        await service.get_file(seeded, draft_id)


async def test_bad_index_and_not_ready(seeded: AsyncSession) -> None:
    draft_id = await drafted(seeded, honest_draft())
    with pytest.raises(NotFoundError):
        await service.decide_edit(seeded, draft_id, 3, True)
    profile_id, job_id = await ids(seeded, 5)
    pending = await service.create_draft(seeded, profile_id=profile_id, job_id=job_id)
    with pytest.raises(ConflictError):
        await service.decide_edit(seeded, pending.id, 0, True)
    with pytest.raises(ConflictError):
        await service.approve(seeded, pending.id)


async def test_a_new_draft_replaces_an_undecided_one_only(seeded: AsyncSession) -> None:
    first = await drafted(seeded, honest_draft())
    second = await drafted(seeded, honest_draft())
    assert await seeded.get(TailoredResume, first) is None
    await service.approve(seeded, second)
    await seeded.commit()
    third = await drafted(seeded, honest_draft())
    profile_id, job_id = await ids(seeded)
    count = await seeded.scalar(
        select(func.count()).where(
            TailoredResume.profile_id == profile_id, TailoredResume.job_id == job_id
        )
    )
    assert count == 2 and third != second


async def test_an_invalid_reply_fails_the_draft(seeded: AsyncSession) -> None:
    draft_id = await drafted(seeded, {"edits": [{"section": "nope"}]})  # type: ignore[arg-type]
    view = await service.get(seeded, draft_id)
    assert view.draft_status == "failed" and view.draft_error


async def test_applications_public_and_hosted(seeded: AsyncSession) -> None:
    public = await drafted(seeded, honest_draft())
    with pytest.raises(ConflictError):
        await service.record_application(seeded, public)  # not approved yet
    await service.approve(seeded, public)
    applied = await service.record_application(seeded, public)
    assert applied.channel == "external" and applied.status == "submitted"
    assert applied.posting_url == JOBS[80]["url"] and applied.created
    again = await service.record_application(seeded, public)
    assert again.id == applied.id and not again.created

    _, job_id = await ids(seeded, 12)
    await seeded.execute(update(Job).where(Job.id == job_id).values(origin="hosted"))
    await seeded.commit()
    hosted = await drafted(seeded, honest_draft(), job_index=12)
    await service.approve(seeded, hosted)
    # P3-S4: a hosted job is applied to through /api/applications, never here.
    with pytest.raises(ConflictError) as refused:
        await service.record_application(seeded, hosted)
    assert refused.value.code == "apply_in_product"
    assert "/api/applications" in refused.value.message
