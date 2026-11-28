"""The one function that decides what a company may read about an introduction.

| state                          | profile view        | contact details |
|--------------------------------|---------------------|-----------------|
| requested                      | CompanyProfileView  | no              |
| declined, expired ("no_reply") | CompanyProfileView  | no              |
| accepted                       | CompanyProfileView  | yes             |
| withdrawn (hid, blocked, left) | invisible (None)    | no              |
| accepted, person deleted       | None (B39)          | no              |

A profile the organization may no longer see (hidden, blocked) is invisible,
except an accepted introduction, which keeps its status, dates and the contact
details the company was already sent, but not the profile.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.intros.schemas import CompanyIntroduction, CompanyStatus, ContactDetails
from app.companies.models import Introduction
from app.contracts.enums import IntroductionStatus
from app.core import users
from app.people import service as people_service

_STATUS = {
    IntroductionStatus.REQUESTED.value: CompanyStatus.REQUESTED,
    IntroductionStatus.ACCEPTED.value: CompanyStatus.ACCEPTED,
    IntroductionStatus.DECLINED.value: CompanyStatus.DECLINED,
    IntroductionStatus.EXPIRED.value: CompanyStatus.NO_REPLY,
}


async def contact_details(session: AsyncSession, profile_id: uuid.UUID) -> ContactDetails:
    record = await people_service.get_profile(session, profile_id)
    email = record.contact.email or await users.get_user_email(session, record.user_id)
    return ContactDetails(name=record.contact.full_name, email=email, phone=record.contact.phone)


async def company_view(
    session: AsyncSession, row: Introduction, organization_id: uuid.UUID
) -> CompanyIntroduction | None:
    """What ``organization_id`` may read of ``row``, or None when it may read nothing."""
    if row.withdrawn_at is not None:
        return None
    accepted = row.status == IntroductionStatus.ACCEPTED.value
    profile = None
    if row.profile_id is not None:
        profile = await people_service.get_profile_for_company(
            session, row.profile_id, organization_id
        )
    if profile is None and not accepted:
        return None
    contact = None
    if accepted and row.profile_id is not None:
        contact = await contact_details(session, row.profile_id)
    return CompanyIntroduction(
        id=row.id,
        role_id=row.role_id,
        profile_id=row.profile_id,
        status=_STATUS[row.status],
        requested_at=row.created_at,
        expires_at=row.expires_at,
        decided_at=row.decided_at,
        introduced_at=row.introduced_at,
        note=row.note,
        profile=profile,
        contact=contact,
    )
