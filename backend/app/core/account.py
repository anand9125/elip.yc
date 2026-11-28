"""A person's own account: export everything we hold about them, or delete it.

Mounted at ``/api/account`` by ``app.main``.

Export reads the profile and the matches through their modules' services. The
other categories have no service reader yet, so they are read from their
tables here (listed as change requests in the P2-S5 report).

Delete removes every row that can hold the person's data, then their stored
files, and ends every session (the session rows go with the user). One
``audit_log`` row records that a deletion happened, with no personal data.
Deleting an account that is already gone does nothing and is not an error.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import Uuid, any_, delete, func, literal, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.models import Conversation, MemoryEvent, Message
from app.companies.models import Hire, Introduction, OrgMember, Shortlist
from app.contracts import MatchStatus
from app.core.audit_models import AuditLog
from app.core.auth import CurrentUser, get_current_user
from app.core.auth_models import AuthIdentity, OtpCode, Session, User
from app.core.auth_sessions import clear_session_cookies
from app.core.db import Base, get_session
from app.core.errors import BadRequestError
from app.core.files import get_file_store
from app.delivery.digest.models import DigestSettings
from app.delivery.models import Application, Digest, Notification, TailoredResume
from app.matching import service as matching_service
from app.matching.models import Match, MatchFeedback, MatchHistory, MatchRun
from app.people import service as people_service
from app.people.models import (
    EmployerBlock,
    Preference,
    Profile,
    ProfileEducation,
    ProfileExperience,
    ProfileSkill,
    Resume,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/account", tags=["account"])

DbSession = Annotated[AsyncSession, Depends(get_session, scope="function")]
User_ = Annotated[CurrentUser, Depends(get_current_user)]

EXPORT_VERSION = 1
DELETED_ACTION = "account.deleted"

# Columns that are secrets of the system, not data about the person.
_SKIP_COLUMNS = {"token_hash", "code_hash", "embedding"}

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
)


def _plain(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return value


def _row(obj: Base, skip: set[str] | None = None) -> dict[str, Any]:
    omit = _SKIP_COLUMNS | (skip or set())
    return {
        c.key: _plain(getattr(obj, c.key)) for c in obj.__mapper__.column_attrs if c.key not in omit
    }


async def _rows(session: AsyncSession, stmt: Any, skip: set[str] | None = None) -> list[Any]:
    return [_row(r, skip) for r in (await session.scalars(stmt)).all()]


async def build_export(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """Everything the product holds about one person, as plain JSON values."""
    user = await session.get(User, user_id)
    if user is None:
        raise BadRequestError("This account no longer exists.", code="account_gone")

    out: dict[str, Any] = {
        "export_version": EXPORT_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "account": {
            "user": _row(user),
            "sign_in_methods": await _rows(
                session, select(AuthIdentity).where(AuthIdentity.user_id == user_id)
            ),
            "sessions": await _rows(
                session,
                select(Session).where(Session.user_id == user_id).order_by(Session.created_at),
            ),
            "organizations": await _rows(
                session, select(OrgMember).where(OrgMember.user_id == user_id)
            ),
        },
    }

    conversations = (
        await session.scalars(
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.created_at)
        )
    ).all()
    conv_out = []
    for conv in conversations:
        conv_out.append(
            {
                **_row(conv),
                "messages": await _rows(
                    session,
                    select(Message)
                    .where(Message.conversation_id == conv.id)
                    .order_by(Message.created_at),
                ),
                "memory_events": await _rows(
                    session,
                    select(MemoryEvent)
                    .where(MemoryEvent.conversation_id == conv.id)
                    .order_by(MemoryEvent.created_at),
                ),
            }
        )
    out["conversations"] = conv_out
    out["notifications"] = await _rows(
        session,
        select(Notification)
        .where(Notification.user_id == user_id)
        .order_by(Notification.created_at),
    )

    profile = await session.scalar(select(Profile).where(Profile.user_id == user_id))
    if profile is None:
        for key in EXPORT_CATEGORIES:
            out.setdefault(key, None if key in ("profile", "digest_settings") else [])
        return out

    pid = profile.id
    record = await people_service.get_profile(session, pid)
    out["profile"] = {
        "record": record.model_dump(mode="json"),
        "row": _row(profile),
        "experiences": await _rows(
            session, select(ProfileExperience).where(ProfileExperience.profile_id == pid)
        ),
        "education": await _rows(
            session, select(ProfileEducation).where(ProfileEducation.profile_id == pid)
        ),
        "skills": await _rows(session, select(ProfileSkill).where(ProfileSkill.profile_id == pid)),
    }
    out["resumes"] = await _rows(
        session, select(Resume).where(Resume.profile_id == pid).order_by(Resume.created_at)
    )
    # Every preference row, closed ones included: that is the history.
    out["preferences"] = await _rows(
        session,
        select(Preference).where(Preference.profile_id == pid).order_by(Preference.created_at),
    )
    out["employer_blocks"] = await _rows(
        session, select(EmployerBlock).where(EmployerBlock.profile_id == pid)
    )
    settings_row = await session.scalar(
        select(DigestSettings).where(DigestSettings.profile_id == pid)
    )
    out["digest_settings"] = _row(settings_row) if settings_row else None

    # Matches through the matching service (with reasons), plus each one's history.
    records = []
    for status in (MatchStatus.KEPT, MatchStatus.RULED_OUT):
        offset = 0
        while True:
            page = await matching_service.list_matches(
                session, pid, status=status, limit=200, offset=offset
            )
            records += page
            if len(page) < 200:
                break
            offset += 200
    match_ids = [m.id for m in records]
    history = await _rows(
        session,
        select(MatchHistory)
        .where(MatchHistory.match_id.in_(match_ids))
        .order_by(MatchHistory.created_at),
    )
    by_match: dict[str, list[dict[str, Any]]] = {}
    for h in history:
        by_match.setdefault(h["match_id"], []).append(h)
    out["matches"] = [
        {**m.model_dump(mode="json"), "history": by_match.get(str(m.id), [])} for m in records
    ]
    out["match_runs"] = await _rows(
        session,
        select(MatchRun)
        .where(MatchRun.subject_kind == "profile", MatchRun.subject_id == pid)
        .order_by(MatchRun.created_at),
    )
    out["feedback"] = await _rows(
        session,
        select(MatchFeedback)
        .join(Match, Match.id == MatchFeedback.match_id)
        .where(Match.profile_id == pid)
        .order_by(MatchFeedback.created_at),
    )
    out["digests"] = await _rows(
        session, select(Digest).where(Digest.profile_id == pid).order_by(Digest.digest_date)
    )
    out["tailored_resumes"] = await _rows(
        session, select(TailoredResume).where(TailoredResume.profile_id == pid)
    )
    out["applications"] = await _rows(
        session, select(Application).where(Application.profile_id == pid)
    )
    out["introductions"] = await _rows(
        session, select(Introduction).where(Introduction.profile_id == pid)
    )
    return out


async def delete_account(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """Remove every row about the person and then their files.

    Returns False when the account was already gone (nothing is done then).
    Commits the session.
    """
    user = await session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        return False
    email = user.email
    profile_ids = list(
        (await session.scalars(select(Profile.id).where(Profile.user_id == user_id))).all()
    )

    file_keys: list[str] = []
    entity_ids: list[uuid.UUID] = [user_id, *profile_ids]
    if profile_ids:
        file_keys += [
            k
            for k in (
                await session.scalars(
                    select(Resume.file_key).where(Resume.profile_id.in_(profile_ids))
                )
            ).all()
            if k
        ]
        file_keys += [
            k
            for k in (
                await session.scalars(
                    select(TailoredResume.file_key).where(
                        TailoredResume.profile_id.in_(profile_ids)
                    )
                )
            ).all()
            if k
        ]
        for model in (Preference, Resume, Match, EmployerBlock, TailoredResume, Introduction):
            entity_ids += (
                await session.scalars(select(model.id).where(model.profile_id.in_(profile_ids)))
            ).all()

        match_ids = list(
            (await session.scalars(select(Match.id).where(Match.profile_id.in_(profile_ids)))).all()
        )
        # Shortlists belong to companies; take this person's matches out of them.
        for mid in match_ids:
            await session.execute(
                update(Shortlist)
                .where(literal(mid, Uuid) == any_(Shortlist.entries))
                .values(entries=func.array_remove(Shortlist.entries, mid))
            )
        # Hires point at introductions with RESTRICT; they are about this person too.
        intro_ids = select(Introduction.id).where(Introduction.profile_id.in_(profile_ids))
        await session.execute(delete(Hire).where(Hire.introduction_id.in_(intro_ids)))
        # Runs have no foreign key to the profile.
        await session.execute(
            delete(MatchRun).where(
                MatchRun.subject_kind == "profile", MatchRun.subject_id.in_(profile_ids)
            )
        )

    # Audit rows by them or about their rows can hold before/after copies of their data.
    await session.execute(
        delete(AuditLog).where(
            or_(AuditLog.actor_id == user_id, AuditLog.entity_id.in_(entity_ids))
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
    # The user row; its foreign keys cascade to the profile and everything under it,
    # sessions, sign-in methods, conversations, notifications and memberships.
    await session.execute(delete(User).where(User.id == user_id))
    session.add(
        AuditLog(
            actor_id=None,
            action=DELETED_ACTION,
            entity_type="users",
            entity_id=None,
            after={"profiles": len(profile_ids), "files": len(file_keys)},
        )
    )
    await session.commit()

    store = get_file_store()
    for key in file_keys:
        try:
            await store.delete(key)
        except Exception:  # a missing file is fine; anything else is logged, not raised
            log.exception("account delete: could not remove a file")
    log.info("account deleted", extra={"files": len(file_keys)})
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
