"""Shapes the introduction routes return.

``CompanyIntroduction`` is the only shape a company ever gets. It is built by
``gate.company_view`` and nothing else.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.contracts import CompanyProfileView


class CompanyStatus(StrEnum):
    REQUESTED = "requested"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    NO_REPLY = "no_reply"


class ContactDetails(BaseModel):
    name: str | None = None
    email: str | None = None
    phone: str | None = None


class CompanyIntroduction(BaseModel):
    id: uuid.UUID
    role_id: uuid.UUID
    profile_id: uuid.UUID | None
    status: CompanyStatus
    requested_at: datetime
    expires_at: datetime | None
    decided_at: datetime | None
    introduced_at: datetime | None  # the 12-month rule in the fee terms counts from it
    note: str | None
    profile: CompanyProfileView | None  # None once the person has deleted their account
    contact: ContactDetails | None  # only when ``accepted``


class CandidateIntroduction(BaseModel):
    id: uuid.UUID
    company: str
    role_title: str
    status: str  # requested | accepted | declined | expired
    reasons: list[str] = Field(default_factory=list)
    appeal: str | None = None
    note: str | None = None
    requested_at: datetime
    expires_at: datetime | None
    decided_at: datetime | None
    introduced_at: datetime | None
    decline_reason: str | None = None  # the person's own; never sent to the company
    show_again_requested: bool = False


class RequestBody(BaseModel):
    role_id: uuid.UUID
    profile_id: uuid.UUID
    note: str | None = Field(default=None, max_length=2000)


class DeclineBody(BaseModel):
    reason: str | None = Field(default=None, max_length=4000)


class RespondBody(BaseModel):
    token: str
    decision: str = Field(pattern="^(accept|decline)$")
    reason: str | None = Field(default=None, max_length=4000)


class RespondPreview(BaseModel):
    """What the confirm page shows. Opening a link changes nothing."""

    introduction: CandidateIntroduction
    action: str | None = None
    can_respond: bool
