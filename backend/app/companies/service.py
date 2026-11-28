"""The public interface of the `companies` module.

Other modules call functions in this file and nothing else in this package.
P3-S3 adds ``excluded_profile_ids_for_role`` (people the shortlist must not
show a role again) and ``withdraw_introductions_for_profile``.

Phase 1 needs only two reads: an organization's domain (for employer blocks)
and the organization behind a public company (for job-to-people matching).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ColumnElement, Uuid, any_, delete, func, literal, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.applications import service as _applications  # P3-S4
from app.companies.explain import service as _explain  # P3-S6
from app.companies.hires import service as hires_service  # P3-S5
from app.companies.intros import service as _intros  # P3-S3
from app.companies.models import Organization, OrgMember, Role, Shortlist
from app.companies.orgs import service as orgs_service  # P3-S1
from app.companies.orgs.service import is_member_expr  # P3-S1: re-export for people.privacy
from app.core import userdata

__all__ = [
    "applied_job_ids",
    "delete_for_user",
    "export_for_user",
    "get_organization_domain",
    "is_member_expr",
    "organization_domain_expr",
    "organization_exists_expr",
    "organization_for_company",
    "role_info_for_job",
]


def organization_domain_expr(organization_id: uuid.UUID) -> ColumnElement[str | None]:
    """The organization's lower-case domain as a scalar SQL subquery.

    For queries that filter on it in the database (``people.privacy``).
    """
    return (
        select(func.lower(Organization.domain))
        .where(Organization.id == organization_id)
        .scalar_subquery()
    )


def organization_exists_expr(organization_id: uuid.UUID) -> ColumnElement[bool]:
    """True in SQL when the organization exists."""
    return select(Organization.id).where(Organization.id == organization_id).exists()


async def get_organization_domain(session: AsyncSession, organization_id: uuid.UUID) -> str | None:
    """The organization's domain, lower case, or None (no domain, or no such organization)."""
    domain = await session.scalar(
        select(Organization.domain).where(Organization.id == organization_id)
    )
    return domain.lower() if domain else None


async def organization_for_company(
    session: AsyncSession, company_id: uuid.UUID
) -> uuid.UUID | None:
    """The organization that claimed this public company, or None when none has."""
    return await session.scalar(
        select(Organization.id)
        .where(Organization.company_id == company_id)
        .order_by(Organization.created_at, Organization.id)
        .limit(1)
    )


# --- export and delete (B37) --------------------------------------------------------


async def _profile_ids(session: AsyncSession, user_id: uuid.UUID) -> list[uuid.UUID]:
    from app.people import service as people_service

    return await people_service.profile_ids_for_user(session, user_id)


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """``organizations`` (memberships), ``introductions`` and ``hires`` about the person."""
    from app.companies.roles import service as roles_service  # P3-S2

    return {
        **await roles_service.export_for_user(session, user_id),  # P3-S2
        **await _explain.export_for_user(session, user_id),  # P3-S6: company explanations
        **await orgs_service.export_for_user(session, user_id),  # P3-S1: invitations
        "organizations": await userdata.rows(
            session, select(OrgMember).where(OrgMember.user_id == user_id)
        ),
        **await _intros.export_for_user(session, user_id),  # P3-S3: "introductions"
        **await _applications.export_for_user(session, user_id),  # P3-S4
        **await hires_service.export_for_user(session, user_id),  # P3-S5: hires, claims, refunds
    }


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    """Delete memberships, introductions and hires about the person, and take the
    person's matches out of every shortlist. Roles they created stay with the
    company and lose their author. Hires survive anonymised (B39)."""
    from app.companies.roles import service as roles_service  # P3-S2
    from app.matching import service as matching_service

    out = userdata.Deletion()
    out.add(await roles_service.delete_for_user(session, user_id))  # P3-S2
    out.add(await _explain.delete_for_user(session, user_id))  # P3-S6
    # P3-S1: invitations; close organizations this person is the last owner of.
    out.add(await orgs_service.delete_for_user(session, user_id))
    # P3-S5: hires survive anonymised (B39); runs before introductions lose the person.
    out.add(await hires_service.delete_for_user(session, user_id))
    pids = await _profile_ids(session, user_id)
    if pids:
        for mid in await matching_service.match_ids_for_profiles(session, pids):
            await session.execute(
                update(Shortlist)
                .where(literal(mid, Uuid) == any_(Shortlist.entries))
                .values(entries=func.array_remove(Shortlist.entries, mid))
            )
    # P3-S4: applications first (withdrawing an unopened one withdraws its introduction).
    out.add(await _applications.delete_for_user(session, user_id))
    # P3-S3: introductions (accepted ones survive anonymised, B39).
    out.add(await _intros.delete_for_user(session, user_id))
    await session.execute(update(Role).where(Role.created_by == user_id).values(created_by=None))
    await session.execute(delete(OrgMember).where(OrgMember.user_id == user_id))
    return out


# --- introductions (P3-S3) ----------------------------------------------------------


async def excluded_profile_ids_for_role(
    session: AsyncSession, role_id: uuid.UUID
) -> set[uuid.UUID]:
    """People who declined or did not reply to this role and have not asked to be
    shown again. The shortlist leaves them out."""
    return await _intros.excluded_profile_ids(session, role_id)


async def withdraw_introductions_for_profile(session: AsyncSession, profile_id: uuid.UUID) -> int:
    """Withdraw open requests to this person now (call when they hide or block).
    The periodic task and every read do it anyway; this makes it immediate."""
    return await _intros.withdraw_for_profile(session, profile_id)


# --- applications (P3-S4) -----------------------------------------------------------

role_info_for_job = _applications.role_info_for_job
applied_job_ids = _applications.applied_job_ids
