"""Matches: the judge's verdict, the stored match and the result of a run."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Self

from pydantic import Field, model_validator

from app.contracts.base import Contract
from app.contracts.enums import (
    MatchLabel,
    MatchStatus,
    MatchSubjectKind,
    MatchTrigger,
)


class JudgeVerdict(Contract):
    """What the judge (an LLM, structured output) says about one person and one job.

    A ``kept`` verdict has a ``label``. A ``ruled_out`` verdict has a
    ``ruled_out_reason``. Every reason must be grounded in the profile or a
    stated preference; every gap must be grounded in the job.
    """

    status: MatchStatus
    label: MatchLabel | None = None
    headline_reason: str  # one line shown first
    reasons: list[str] = Field(default_factory=list)  # why it fits
    gaps: list[str] = Field(default_factory=list)  # what the job asks that the person lacks
    to_check: list[str] = Field(default_factory=list)  # unknown or unverified; ask or verify
    appeal: str | None = None  # why the role might appeal to the person (company side)
    ruled_out_reason: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.status is MatchStatus.KEPT and self.label is None:
            raise ValueError("a kept verdict needs a label")
        if self.status is MatchStatus.RULED_OUT and not self.ruled_out_reason:
            raise ValueError("a ruled_out verdict needs a ruled_out_reason")
        return self


class MatchData(JudgeVerdict):
    """One person and one job, with the decision and its reasons."""

    profile_id: uuid.UUID
    job_id: uuid.UUID
    score: float | None = None  # 0..1, higher is better; orders matches within a label
    ruled_out_by: uuid.UUID | None = None  # the preference row that ruled it out, if one did
    # True when the match is ``ruled_out`` only because the per-company cap held it
    # back (the judge kept it). A held-back match is not a "no"; it can come back.
    held_back: bool = False


class MatchRecord(MatchData):
    """A stored match. Unique on (profile_id, job_id)."""

    id: uuid.UUID
    run_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class FunnelCounts(Contract):
    """How many candidates were left after each funnel stage."""

    eligible: int = 0  # passed the hard filter (stage 1)
    removed_by_dealbreaker: int = 0  # removed at stage 1 by a dealbreaker
    retrieved: int = 0  # stage 2
    reranked: int = 0  # stage 3
    judged: int = 0  # stage 4 (judge calls actually made)
    judge_cache_hits: int = 0  # pairs reused from an earlier run
    kept: int = 0
    ruled_out: int = 0
    # Added in P2-S8 (were extra keys on the run before; same meaning).
    removed_by_location: int = 0  # removed at stage 1 by the location rule (B25)
    unreachable_in_retrieval: int = 0  # eligible but not reached by retrieval
    collapsed_duplicates: int = 0  # the same posting seen twice, collapsed to one
    capped_per_company: int = 0  # cut before judging by the per-company candidate cap
    held_back: int = 0  # kept by the judge, then held back by the per-company list cap


class MatchRunResult(Contract):
    run_id: uuid.UUID
    subject_kind: MatchSubjectKind
    subject_id: uuid.UUID
    trigger: MatchTrigger
    skipped: bool = False  # True when nothing changed since the last run
    counts: FunnelCounts = Field(default_factory=FunnelCounts)
    cost_usd: float = 0.0
    duration_ms: int = 0
    matches: list[MatchRecord] = Field(default_factory=list)
