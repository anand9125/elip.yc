"""Shapes for tailoring: what the model returns, what is stored, what callers see."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from app.contracts import ApplicationChannel, ApplicationStatus, TailoredResumeStatus

Section = Literal["summary", "experience", "skills"]


class DraftStatus(StrEnum):
    """Where the drafting task is. Separate from the decision status."""

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


# --- what the model returns ---------------------------------------------------------


class RawEdit(BaseModel):
    """One proposed change, as the model writes it."""

    section: Section
    # For an experience bullet: the index of the job in the profile (newest first)
    # and of the bullet inside it. Ignored for the summary and skills.
    experience_index: int | None = None
    bullet_index: int | None = None
    before: str = Field(description="The exact current text being replaced")
    after: str = Field(description="The new text")
    reason: str = Field(description="Why this helps for this job, in one sentence")


class RawDraft(BaseModel):
    edits: list[RawEdit] = Field(default_factory=list)


# --- what is stored and shown --------------------------------------------------------


class TailoredEdit(BaseModel):
    section: Section
    experience_index: int | None = None
    bullet_index: int | None = None
    before: str
    after: str
    reason: str
    accepted: bool | None = None


class DroppedEdit(BaseModel):
    section: str
    before: str
    after: str
    reason: str  # why grounding dropped it
    rule: str  # "before_not_found", "new_number", "new_name", "new_skill", "gap", "no_change", ...


class TailoredResumeView(BaseModel):
    id: uuid.UUID
    profile_id: uuid.UUID
    job_id: uuid.UUID
    status: TailoredResumeStatus
    draft_status: DraftStatus
    draft_error: str | None = None
    edits: list[TailoredEdit] = Field(default_factory=list)
    dropped_edits: list[DroppedEdit] = Field(default_factory=list)
    prompt_version: str | None = None
    file_key: str | None = None
    decided_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ApplicationView(BaseModel):
    id: uuid.UUID
    profile_id: uuid.UUID
    job_id: uuid.UUID
    tailored_resume_id: uuid.UUID | None
    channel: ApplicationChannel
    status: ApplicationStatus
    submitted_at: datetime | None
    posting_url: str | None = None  # for a public job: where the person applied
    created: bool = True  # False when the application already existed


class TailoredResumeSummary(BaseModel):
    """One row of the person's tailored-resume list: no edits, the job named."""

    id: uuid.UUID
    job_id: uuid.UUID
    job_title: str | None
    company_name: str | None
    status: TailoredResumeStatus
    draft_status: DraftStatus
    edit_count: int
    applied: bool
    created_at: datetime
    updated_at: datetime


class TailoredResumeList(BaseModel):
    items: list[TailoredResumeSummary]


class ApplicationSummary(ApplicationView):
    job_title: str | None = None
    company_name: str | None = None


class ApplicationList(BaseModel):
    items: list[ApplicationSummary]
