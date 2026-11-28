"""The public interface of the `delivery` module.

Other modules call functions in this file and nothing else in this package.

``notify(session, user_id, kind, payload)`` adds an in-app notification in the
caller's transaction and returns its id.

``export_for_user`` and ``delete_for_user`` cover digests, digest settings,
notifications, tailored resumes and applications (B37).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import userdata
from app.delivery.digest.models import DigestSettings
from app.delivery.digest.notifications import notify
from app.delivery.models import Application, Digest, Notification, TailoredResume

__all__ = ["delete_for_user", "export_for_user", "notify"]


async def _profile_ids(session: AsyncSession, user_id: uuid.UUID) -> list[uuid.UUID]:
    from app.people import service as people_service

    return await people_service.profile_ids_for_user(session, user_id)


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """``digest_settings``, ``digests``, ``notifications``, ``tailored_resumes``, ``applications``."""
    pids = await _profile_ids(session, user_id)
    settings_row = (
        await session.scalar(select(DigestSettings).where(DigestSettings.profile_id.in_(pids)))
        if pids
        else None
    )
    return {
        "digest_settings": userdata.row(settings_row) if settings_row else None,
        "digests": await userdata.rows(
            session,
            select(Digest).where(Digest.profile_id.in_(pids)).order_by(Digest.digest_date),
        ),
        "notifications": await userdata.rows(
            session,
            select(Notification)
            .where(Notification.user_id == user_id)
            .order_by(Notification.created_at),
        ),
        "tailored_resumes": await userdata.rows(
            session, select(TailoredResume).where(TailoredResume.profile_id.in_(pids))
        ),
        "applications": await userdata.rows(
            session, select(Application).where(Application.profile_id.in_(pids))
        ),
    }


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    """Delete those rows. Returns the tailored-resume PDFs and their folder."""
    out = userdata.Deletion()
    pids = await _profile_ids(session, user_id)
    await session.execute(delete(Notification).where(Notification.user_id == user_id))
    if not pids:
        return out
    out.files += [
        k
        for k in await session.scalars(
            select(TailoredResume.file_key).where(TailoredResume.profile_id.in_(pids))
        )
        if k
    ]
    out.folders += [f"tailored-resumes/{pid}" for pid in pids]
    out.entity_ids += list(
        await session.scalars(select(TailoredResume.id).where(TailoredResume.profile_id.in_(pids)))
    )
    for model in (Application, TailoredResume, Digest, DigestSettings):
        await session.execute(delete(model).where(model.profile_id.in_(pids)))
    return out
