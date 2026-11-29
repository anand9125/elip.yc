"""Request and response shapes for applications (P3-S4)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.companies.intros.schemas import ContactDetails
from app.contracts import CompanyProfileView

State = Literal["submitted", "withdrawn"]
Review = Literal["new", "reviewing", "interview", "rejected", "offer"]
SettableReview = Literal["reviewing", "interview", "rejected", "offer"]
Source = Literal["tailored", "primary"]


class ApplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: uuid.UUID
    # An approved tailored resume for this job; omit (or null) to send the primary resume.
    tailored_resume_id: uuid.UUID | None = None


class ResumeOption(BaseModel):
    id: uuid.UUID
    file_name: str | None = None
    decided_at: datetime | None = None  # tailored: when it was approved


class CandidateApplication(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    role_id: uuid.UUID
    role_title: str
    company: str
    slug: str | None = None  # the public page, while the role is published
    state: State
    review_status: Review
    resume_source: Source
    tailored_resume_id: uuid.UUID | None = None
    file_name: str | None = None
    consent_text: str
    submitted_at: datetime
    opened_at: datetime | None = None
    review_status_at: datetime | None = None
    withdrawn_at: datetime | None = None
    can_withdraw: bool


class ApplyOptions(BaseModel):
    """What the web shows before the click: the consent text and the resumes."""

    job_id: uuid.UUID
    role_id: uuid.UUID
    role_title: str
    company: str
    consent_text: str
    can_apply: bool
    # Why not, when ``can_apply`` is false: role_not_open, employer_blocked,
    # own_organization, no_profile, no_resume, already_applied.
    reason: str | None = None
    message: str | None = None
    primary_resume: ResumeOption | None = None
    tailored_resumes: list[ResumeOption] = Field(default_factory=list)
    application: CandidateApplication | None = None


class CompanyApplication(BaseModel):
    """One application as the company reads it. ``contact`` and ``resume_url``
    are filled when the application is opened (``GET /applications/{id}``)."""

    id: uuid.UUID
    role_id: uuid.UUID
    job_id: uuid.UUID
    profile_id: uuid.UUID | None = None
    introduction_id: uuid.UUID | None = None  # P3-S8: a hire is reported against it
    name: str | None = None
    review_status: Review
    applied_directly: bool  # not on the role's current shortlist
    submitted_at: datetime
    opened_at: datetime | None = None
    review_status_at: datetime | None = None
    resume_source: Source
    file_name: str | None = None
    profile: CompanyProfileView | None = None  # None when the person hid the profile
    contact: ContactDetails | None = None
    resume_url: str | None = None


class CompanyApplicationList(BaseModel):
    role_id: uuid.UUID
    items: list[CompanyApplication]


class StatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: SettableReview


class PublicPage(BaseModel):
    role_id: uuid.UUID
    job_id: uuid.UUID
    slug: str
    path: str  # web path, e.g. /jobs/senior-backend-engineer-k3x9…
    url: str
    api_path: str  # GET this for the page data
