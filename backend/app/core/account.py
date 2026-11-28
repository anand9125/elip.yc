"""A person's own account: export everything we hold about them, or delete it.

Mounted at ``/api/account`` by ``app.main``.

Export and delete call each module's ``export_for_user`` and
``delete_for_user`` (B37, ``app.core.userdata``); this file reads only the
core tables (users, sign-in methods, sessions, codes, audit). Delete removes
every row that can hold the person's data, then their stored files and their
folders (B35), and ends every session (the session rows go with the user). One
``audit_log`` row records that a deletion happened, with no personal data.
Deleting an account that is already gone does nothing and is not an error.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import service as agent_service
from app.companies import service as companies_service
from app.core import userdata
from app.core.audit_models import AuditLog
from app.core.auth import CurrentUser, get_current_user
from app.core.auth_models import AuthIdentity, OtpCode, Session, User
from app.core.auth_sessions import clear_session_cookies
from app.core.db import get_session
from app.core.errors import BadRequestError
from app.core.files import get_file_store
from app.delivery import service as delivery_service
from app.matching import service as matching_service
from app.people import service as people_service

log = logging.getLogger(__name__)

router = APIRouter(prefix="/account", tags=["account"])

DbSession = Annotated[AsyncSession, Depends(get_session, scope="function")]
User_ = Annotated[CurrentUser, Depends(get_current_user)]

EXPORT_VERSION = 2
DELETED_ACTION = "account.deleted"

# Every module that keeps rows about a person, in deletion order: the ones whose
# rows point at others' rows go first (companies' hires point at introductions,
# which point at matches, which point at the profile).
MODULES = (companies_service, delivery_service, agent_service, matching_service, people_service)

# Every top-level key of the export, in order. Tests check them all.
EXPORT_CATEGORIES = (
    "account",
    "profile",
    "resumes",
    "preferences",
    "employer_blocks",
    "digest_settings",
    "matches",
    "match_runs",
    "feedback",
    "conversations",
    "digests",
    "notifications",
    "tailored_resumes",
    "applications",
    "introductions",
    "hires",
)


async def build_export(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """Everything the product holds about one person, as plain JSON values."""
    user = await session.get(User, user_id)
    if user is None:
        raise BadRequestError("This account no longer exists.", code="account_gone")

    account: dict[str, Any] = {
        "user": userdata.row(user),
        "sign_in_methods": await userdata.rows(
            session, select(AuthIdentity).where(AuthIdentity.user_id == user_id)
        ),
        "sessions": await userdata.rows(
            session,
            select(Session).where(Session.user_id == user_id).order_by(Session.created_at),
        ),
    }
    parts: dict[str, Any] = {}
    for module in MODULES:
        parts.update(await module.export_for_user(session, user_id))
    # Memberships have always been listed under the account.
    account["organizations"] = parts.pop("organizations", [])
    out: dict[str, Any] = {
        "export_version": EXPORT_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "account": account,
    }
    for key in EXPORT_CATEGORIES[1:]:
        out[key] = parts.pop(key, None if key in ("profile", "digest_settings") else [])
    if parts:  # a module returned a category this file does not list yet
        out.update(parts)
    return out


async def delete_account(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """Remove every row about the person and then their files and folders (B35).

    Returns False when the account was already gone (nothing is done then).
    Commits the session.
    """
    user = await session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        return False
    email = user.email
    profile_ids = await people_service.profile_ids_for_user(session, user_id)

    done = userdata.Deletion(entity_ids=[user_id])
    for module in MODULES:
        done.add(await module.delete_for_user(session, user_id))

    # Audit rows by them or about their rows can hold before/after copies of their data.
    await session.execute(
        delete(AuditLog).where(
            or_(AuditLog.actor_id == user_id, AuditLog.entity_id.in_(done.entity_ids))
        )
    )
    await session.execute(delete(OtpCode).where(func.lower(OtpCode.email) == email.lower()))
    # Queued work for this person: nothing left to do it for.
    for ident in (user_id, *profile_ids):
        await session.execute(
            text(
                "DELETE FROM procrastinate_jobs WHERE status = 'todo' AND args::text LIKE :needle"
            ),
            {"needle": f"%{ident}%"},
        )
    # The user row; sessions and sign-in methods cascade with it.
    await session.execute(delete(User).where(User.id == user_id))
    session.add(
        AuditLog(
            actor_id=None,
            action=DELETED_ACTION,
            entity_type="users",
            entity_id=None,
            after={"profiles": len(profile_ids), "files": len(done.files)},
        )
    )
    await session.commit()

    store = get_file_store()
    for key in done.files:
        try:
            await store.delete(key)
        except Exception:  # a missing file is fine; anything else is logged, not raised
            log.exception("account delete: could not remove a file")
    for folder in done.folders:
        try:
            await store.delete_folder(folder)
        except Exception:
            log.exception("account delete: could not remove a folder")
    log.info("account deleted", extra={"files": len(done.files)})
    return True


class DeleteBody(BaseModel):
    confirm: str


class DeleteResult(BaseModel):
    deleted: bool


@router.get("/export", response_model=dict[str, Any])
async def export_account(session: DbSession, user: User_) -> Response:
    """One JSON file of everything the product holds about the signed-in person."""
    data = await build_export(session, user.id)
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    return Response(
        content=json.dumps(data, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="my-data-{stamp}.json"'},
    )


@router.post("/delete", response_model=DeleteResult)
async def delete_my_account(
    body: DeleteBody, response: Response, session: DbSession, user: User_
) -> DeleteResult:
    """Delete the signed-in account and everything about it. ``confirm`` must be
    the account's email, typed by the person. Ends every session."""
    if body.confirm.strip().lower() != user.email.lower():
        raise BadRequestError("Type your email exactly to confirm.", code="confirmation_mismatch")
    deleted = await delete_account(session, user.id)
    clear_session_cookies(response)
    return DeleteResult(deleted=deleted)
