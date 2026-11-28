"""Reads and writes on the matching tables (this module's own)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import case, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import (
    FunnelCounts,
    MatchData,
    MatchLabel,
    MatchRecord,
    MatchStatus,
    MatchSubjectKind,
    MatchTrigger,
)
from app.matching.models import Match, MatchHistory, MatchRun

_COMPARED = (
    "status",
    "label",
    "headline_reason",
    "reasons",
    "gaps",
    "to_check",
    "appeal",
    "ruled_out_reason",
    "ruled_out_by",
)


def to_record(row: Match) -> MatchRecord:
    return MatchRecord(
        id=row.id,
        run_id=row.run_id,
        profile_id=row.profile_id,
        job_id=row.job_id,
        status=MatchStatus(row.status),
        label=MatchLabel(row.label) if row.label else None,
        score=row.score,
        headline_reason=row.headline_reason,
        reasons=list(row.reasons or []),
        gaps=list(row.gaps or []),
        to_check=list(row.to_check or []),
        appeal=row.appeal,
        ruled_out_by=row.ruled_out_by,
        ruled_out_reason=row.ruled_out_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _data_of(row: Match) -> dict[str, Any]:
    return to_record(row).model_dump(
        mode="json", exclude={"id", "run_id", "created_at", "updated_at"}
    )


async def existing_matches(
    session: AsyncSession, profile_ids: Sequence[uuid.UUID], job_ids: Sequence[uuid.UUID]
) -> dict[tuple[uuid.UUID, uuid.UUID], Match]:
    if not profile_ids or not job_ids:
        return {}
    rows = await session.scalars(
        select(Match).where(Match.profile_id.in_(profile_ids), Match.job_id.in_(job_ids))
    )
    return {(r.profile_id, r.job_id): r for r in rows}


async def upsert_match(
    session: AsyncSession,
    data: MatchData,
    *,
    run_id: uuid.UUID,
    judged_profile_hash: str | None,
    judged_job_hash: str | None,
    existing: Match | None = None,
) -> Match:
    """Insert, or update keeping the old version in ``match_history``.

    An update that changes nothing the person sees only moves ``run_id``,
    ``score`` and the judge hashes; it does not add a history row.
    """
    if existing is None:
        existing = await session.scalar(
            select(Match).where(Match.profile_id == data.profile_id, Match.job_id == data.job_id)
        )
    values = data.model_dump(exclude={"profile_id", "job_id"})
    if existing is None:
        row = Match(
            profile_id=data.profile_id,
            job_id=data.job_id,
            run_id=run_id,
            judged_profile_hash=judged_profile_hash,
            judged_job_hash=judged_job_hash,
            version=1,
            **_column_values(values),
        )
        session.add(row)
        await session.flush()
        return row

    changed = any(_norm(getattr(existing, name)) != _norm(values[name]) for name in _COMPARED)
    if changed:
        session.add(
            MatchHistory(
                match_id=existing.id,
                run_id=existing.run_id,
                version=existing.version,
                status=existing.status,
                label=existing.label,
                data=_data_of(existing),
            )
        )
        for name, value in _column_values(values).items():
            setattr(existing, name, value)
        existing.version += 1
    existing.score = data.score
    existing.run_id = run_id
    existing.judged_profile_hash = judged_profile_hash
    existing.judged_job_hash = judged_job_hash
    existing.updated_at = datetime.now(UTC)
    await session.flush()
    return existing


def _norm(value: Any) -> Any:
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    if value is None:
        return None
    return str(value)


def _column_values(values: dict[str, Any]) -> dict[str, Any]:
    out = dict(values)
    for key in ("status", "label"):
        if out.get(key) is not None:
            out[key] = str(out[key].value if hasattr(out[key], "value") else out[key])
    return out


# ------------------------------------------------------------------ runs


async def create_run(
    session: AsyncSession,
    subject_kind: MatchSubjectKind,
    subject_id: uuid.UUID,
    trigger: MatchTrigger,
) -> MatchRun:
    run = MatchRun(
        subject_kind=subject_kind.value,
        subject_id=subject_id,
        trigger=trigger.value,
        started_at=datetime.now(UTC),
    )
    session.add(run)
    await session.flush()
    return run


async def last_completed_run(
    session: AsyncSession, subject_kind: MatchSubjectKind, subject_id: uuid.UUID
) -> MatchRun | None:
    return await session.scalar(
        select(MatchRun)
        .where(
            MatchRun.subject_kind == subject_kind.value,
            MatchRun.subject_id == subject_id,
            MatchRun.finished_at.is_not(None),
            MatchRun.error.is_(None),
            MatchRun.input_hash.is_not(None),
        )
        .order_by(MatchRun.finished_at.desc())
        .limit(1)
    )


def read_counts(run: MatchRun) -> FunnelCounts:
    raw = dict(run.counts or {})
    raw.pop("stage", None)
    return FunnelCounts.model_validate(raw)


def write_counts(run: MatchRun, counts: FunnelCounts, stage: str) -> None:
    run.counts = {**counts.model_dump(), "stage": stage}


async def judge_cost_since(session: AsyncSession, since: datetime, purpose: str) -> float:
    """What the judge calls cost since ``since``, from the gateway's ``llm_calls`` rows.

    The gateway does not hand the cost back to the caller, so this sums its
    rows for our purpose over the run's time window. Two runs judging at the
    same moment in one database would each count the other's calls; the
    worker runs one match task per subject at a time (task lock), and the
    measurement scripts run profiles one after another.
    """
    total = await session.scalar(
        text(
            "SELECT coalesce(sum(cost_usd), 0) FROM llm_calls "
            "WHERE purpose = :purpose AND created_at >= :since"
        ),
        {"purpose": purpose, "since": since},
    )
    return float(total or Decimal(0))


async def list_for_profile(
    session: AsyncSession,
    profile_id: uuid.UUID,
    *,
    status: MatchStatus | None,
    limit: int,
    offset: int,
) -> list[MatchRecord]:
    label_rank = case(
        (Match.label == MatchLabel.STRONG_FIT.value, 0),
        (Match.label == MatchLabel.FIT.value, 1),
        (Match.label == MatchLabel.STRETCH.value, 2),
        else_=3,
    )
    status_rank = case((Match.status == MatchStatus.KEPT.value, 0), else_=1)
    query = select(Match).where(Match.profile_id == profile_id)
    if status is not None:
        query = query.where(Match.status == status.value)
    query = (
        query.order_by(
            status_rank,
            label_rank,
            Match.score.desc().nulls_last(),
            Match.updated_at.desc(),
            Match.id,
        )
        .limit(max(1, min(limit, 200)))
        .offset(max(0, offset))
    )
    return [to_record(row) for row in await session.scalars(query)]


async def kept_for_profile(session: AsyncSession, profile_id: uuid.UUID) -> list[Match]:
    rows = await session.scalars(
        select(Match).where(Match.profile_id == profile_id, Match.status == MatchStatus.KEPT.value)
    )
    return list(rows)


async def list_for_job(
    session: AsyncSession, job_id: uuid.UUID, *, run_id: uuid.UUID | None = None
) -> list[MatchRecord]:
    query = select(Match).where(Match.job_id == job_id)
    if run_id is not None:
        query = query.where(Match.run_id == run_id)
    label_rank = case(
        (Match.label == MatchLabel.STRONG_FIT.value, 0),
        (Match.label == MatchLabel.FIT.value, 1),
        (Match.label == MatchLabel.STRETCH.value, 2),
        else_=3,
    )
    status_rank = case((Match.status == MatchStatus.KEPT.value, 0), else_=1)
    query = query.order_by(status_rank, label_rank, Match.score.desc().nulls_last(), Match.id)
    return [to_record(row) for row in await session.scalars(query)]
