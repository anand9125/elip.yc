"""Everything the agent needs from other modules, in one place.

Most calls go through the other modules' ``service.py``. A few actions the
agent's tools take have no ``service.py`` function yet (starting a match run,
visibility, employer blocks, match feedback); until they do, this file calls
the same code their HTTP routes call, and nothing else in ``app.agent``
reaches past a ``service.py``. Each is listed as a change request in the
P2-S6 report so the owning module can expose it and this file can shrink to
one-line delegations.

Memory (P2-S1) and tailoring (P2-S3) are built in parallel on other branches.
They are looked up when first used; tests replace them with fakes through
:func:`set_memory` and :func:`set_tailoring`.
"""

from __future__ import annotations

import importlib
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import MatchFeedbackAction, MatchSubjectKind, MatchTrigger, ProfileVisibility
from app.people import service as people_service

logger = logging.getLogger(__name__)


# --- memory (P2-S1) ----------------------------------------------------------------


@dataclass(frozen=True)
class MemoryResult:
    """What one memory pass did, normalised from P2-S1's ``MemoryUpdate``."""

    learned: list[str] = field(default_factory=list)
    clarify: str | None = None
    created_ids: list[uuid.UUID] = field(default_factory=list)
    closed_ids: list[uuid.UUID] = field(default_factory=list)
    ok: bool = True
    error: str | None = None

    @classmethod
    def from_update(cls, update: Any) -> MemoryResult:
        return cls(
            learned=[str(x) for x in getattr(update, "learned", None) or []],
            clarify=getattr(update, "clarify", None) or None,
            created_ids=[r.id for r in getattr(update, "created", None) or []],
            closed_ids=[r.id for r in getattr(update, "closed", None) or []],
        )

    def as_json(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "learned": self.learned,
            "clarify": self.clarify,
            "created": [str(i) for i in self.created_ids],
            "closed": [str(i) for i in self.closed_ids],
            **({"error": self.error} if self.error else {}),
        }


class MemoryPort(Protocol):
    async def extract_and_apply(
        self,
        session: AsyncSession,
        *,
        profile_id: uuid.UUID,
        conversation_id: uuid.UUID,
        message_id: uuid.UUID,
        text: str,
        recent_messages: list[dict[str, str]],
    ) -> MemoryResult: ...

    async def context_for_prompt(self, session: AsyncSession, profile_id: uuid.UUID) -> str: ...


async def basic_context(session: AsyncSession, profile_id: uuid.UUID) -> str:
    """The profile and active rules as plain text, from ``people.service`` only."""
    profile = await people_service.get_profile(session, profile_id)
    rules = await people_service.list_active_preferences(session, profile_id)
    lines = [
        f"Headline: {profile.headline or 'unknown'}",
        f"Current: {profile.current_title or 'unknown'} at {profile.current_company or 'unknown'}",
        f"Location: {profile.location or 'unknown'}",
        f"Years of experience: {profile.years_experience if profile.years_experience is not None else 'unknown'}",
        f"Seniority: {profile.seniority.value if profile.seniority else 'unknown'}",
        "Skills: " + (", ".join(s.name for s in profile.skills[:20]) or "none listed"),
    ]
    if rules:
        lines.append("Active rules:")
        lines += [f"- {r.kind.value}: {r.statement}" for r in rules]
    else:
        lines.append("Active rules: none yet")
    return "\n".join(lines)


class _ModuleMemory:
    """P2-S1's ``app.agent.memory.service``, adapted to :class:`MemoryPort`."""

    def __init__(self, module: Any) -> None:
        self._module = module
        types_module = importlib.import_module("app.agent.memory.types")
        self._message = types_module.MemoryMessage

    async def extract_and_apply(
        self,
        session: AsyncSession,
        *,
        profile_id: uuid.UUID,
        conversation_id: uuid.UUID,
        message_id: uuid.UUID,
        text: str,
        recent_messages: list[dict[str, str]],
    ) -> MemoryResult:
        update = await self._module.extract_and_apply(
            session,
            profile_id=profile_id,
            conversation_id=conversation_id,
            message_id=message_id,
            text=text,
            recent_messages=[self._message(**m) for m in recent_messages],
        )
        return MemoryResult.from_update(update)

    async def context_for_prompt(self, session: AsyncSession, profile_id: uuid.UUID) -> str:
        return str(await self._module.context_for_prompt(session, profile_id))


class _NoMemory:
    """Used only while P2-S1 is not merged: learns nothing, says so."""

    async def extract_and_apply(self, session: AsyncSession, **_: Any) -> MemoryResult:
        return MemoryResult(ok=False, error="memory is not available yet")

    async def context_for_prompt(self, session: AsyncSession, profile_id: uuid.UUID) -> str:
        return await basic_context(session, profile_id)


_memory: MemoryPort | None = None


def set_memory(port: MemoryPort | None) -> None:
    global _memory
    _memory = port


def memory() -> MemoryPort:
    global _memory
    if _memory is None:
        try:
            _memory = _ModuleMemory(importlib.import_module("app.agent.memory.service"))
        except ImportError:
            logger.warning("app.agent.memory is not available; memory is off")
            _memory = _NoMemory()
    return _memory


# --- tailoring (P2-S3) -------------------------------------------------------------


class TailoringPort(Protocol):
    async def create_draft(
        self, session: AsyncSession, *, profile_id: uuid.UUID, job_id: uuid.UUID
    ) -> dict[str, Any]: ...


class _ModuleTailoring:
    def __init__(self, module: Any) -> None:
        self._module = module

    async def create_draft(
        self, session: AsyncSession, *, profile_id: uuid.UUID, job_id: uuid.UUID
    ) -> dict[str, Any]:
        view = await self._module.create_draft(session, profile_id=profile_id, job_id=job_id)
        edits = list(getattr(view, "edits", []) or [])
        return {
            "tailored_resume_id": str(view.id),
            "status": str(getattr(view, "status", "draft")),
            "edits": len(edits),
        }


_tailoring: TailoringPort | None = None


def set_tailoring(port: TailoringPort | None) -> None:
    global _tailoring
    _tailoring = port


def tailoring() -> TailoringPort | None:
    """The tailoring service, or None while P2-S3 is not merged."""
    global _tailoring
    if _tailoring is None:
        try:
            _tailoring = _ModuleTailoring(importlib.import_module("app.delivery.tailoring.service"))
        except ImportError:
            return None
    return _tailoring


# --- actions with no service.py function yet (change requests) ---------------------


async def start_match_run(session: AsyncSession, profile_id: uuid.UUID) -> uuid.UUID:
    """What ``POST /api/matching/profiles/{id}/runs`` does: a run row and a queued task."""
    from app.core.queue import enqueue
    from app.matching import store
    from app.matching.tasks import run_for_profile_task

    run = await store.create_run(
        session, MatchSubjectKind.PROFILE, profile_id, MatchTrigger.ON_DEMAND
    )
    await enqueue(
        session,
        run_for_profile_task,
        lock=f"match:profile:{profile_id}",
        profile_id=str(profile_id),
        trigger=MatchTrigger.ON_DEMAND.value,
        run_id=str(run.id),
    )
    return run.id


async def set_visibility(
    session: AsyncSession, profile_id: uuid.UUID, visibility: ProfileVisibility
) -> None:
    from app.people import privacy

    await privacy.set_visibility(session, profile_id, visibility)


async def add_block(session: AsyncSession, profile_id: uuid.UUID, domain: str) -> list[str]:
    """Hide the profile from a domain. Returns every blocked domain afterwards."""
    from app.people import privacy

    await privacy.add_block(session, profile_id, domain)
    return await people_service.list_blocked_domains(session, profile_id)


async def record_feedback(
    session: AsyncSession,
    *,
    match_id: uuid.UUID,
    actor_id: uuid.UUID,
    action: MatchFeedbackAction,
    reason: str | None,
) -> uuid.UUID:
    from app.matching.models import MatchFeedback

    row = MatchFeedback(match_id=match_id, actor_id=actor_id, action=action.value, reason=reason)
    session.add(row)
    await session.flush()
    return row.id
