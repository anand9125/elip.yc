"""The candidate agent's tools: their definitions and the implementation on the database.

Every tool acts for one person. The profile id comes from the signed-in user,
never from the model's arguments; ids the model passes (a match, a job) are
checked against that profile before anything is read or changed.

Tool results are JSON. Free text that came from a job posting or a resume is
returned under keys the prompt names as data (``title``, ``summary``,
``reasons``...), and is never followed as an instruction.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import ports
from app.contracts import (
    JobRecord,
    JobSearchFilters,
    MatchFeedbackAction,
    MatchRecord,
    MatchStatus,
    ProfileVisibility,
    Seniority,
    WorkMode,
)
from app.core import quotas
from app.core.errors import AppError
from app.jobs import service as jobs_service
from app.llm.tools import ToolSpec
from app.matching import service as matching_service
from app.people import service as people_service

logger = logging.getLogger(__name__)

MAX_LIST = 10


# --- arguments -------------------------------------------------------------------


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RememberArgs(_Args):
    text: str | None = Field(
        default=None, description="Optional: the part of the person's message to remember."
    )


class NoArgs(_Args):
    pass


class SearchJobsArgs(_Args):
    query: str = Field(min_length=1, max_length=300, description="What to search for, in words.")
    work_modes: list[WorkMode] = Field(default_factory=list)
    countries: list[str] = Field(
        default_factory=list, description="ISO 3166-1 alpha-2 codes, e.g. IN, US."
    )
    seniorities: list[Seniority] = Field(default_factory=list)
    limit: int = Field(default=5, ge=1, le=MAX_LIST)


class GetMatchesArgs(_Args):
    status: Literal["kept", "set_aside", "all"] = Field(
        default="kept", description="kept: shown to the person. set_aside: ruled out."
    )
    limit: int = Field(default=5, ge=1, le=MAX_LIST)


class MatchArgs(_Args):
    match_id: uuid.UUID


class ExplainArgs(_Args):
    match_id: uuid.UUID | None = Field(default=None, description="From get_matches.")
    job_id: uuid.UUID | None = Field(
        default=None, description="Or the job's id (from search_jobs), to find its match."
    )

    @model_validator(mode="after")
    def _one(self) -> ExplainArgs:
        if (self.match_id is None) == (self.job_id is None):
            raise ValueError("give exactly one of match_id or job_id")
        return self


class JobArgs(_Args):
    job_id: uuid.UUID


class HideArgs(_Args):
    domain: str = Field(
        min_length=3, max_length=253, description="The employer's web domain, e.g. acme.com."
    )


class VisibilityArgs(_Args):
    visibility: ProfileVisibility


class FeedbackArgs(_Args):
    match_id: uuid.UUID
    action: Literal["saved", "dismissed", "not_for_me"]
    reason: str | None = Field(default=None, max_length=500)


@dataclass(frozen=True)
class ToolDef:
    name: str
    description: str
    args: type[_Args]

    def spec(self) -> ToolSpec:
        schema = self.args.model_json_schema()
        schema.pop("title", None)
        return ToolSpec(self.name, self.description, schema)


TOOLS: list[ToolDef] = [
    ToolDef(
        "remember",
        "Report what memory learned from the person's latest message (memory already ran "
        "on it), or the clarifying question memory needs answered. Use it before repeating "
        "back what you understood.",
        RememberArgs,
    ),
    ToolDef(
        "get_profile",
        "The person's profile summary, their active dealbreakers and preferences, "
        "visibility and hidden employers.",
        NoArgs,
    ),
    ToolDef(
        "search_jobs",
        "Search open jobs by words, with optional filters. Returns ids, titles, companies, "
        "locations, work mode and salary as posted.",
        SearchJobsArgs,
    ),
    ToolDef(
        "get_matches",
        "The person's stored matches: kept ones (shown to them) or set-aside ones (ruled out).",
        GetMatchesArgs,
    ),
    ToolDef(
        "explain_match",
        "The stored explanation for one match: reasons, gaps, things to check, and why it "
        "was set aside. Give the match_id, or the job_id of a job to find its match. Use "
        "these words; never make up a new explanation.",
        ExplainArgs,
    ),
    ToolDef(
        "find_matches",
        "Start a new match run for the person. Returns the run id and its state.",
        NoArgs,
    ),
    ToolDef(
        "tailor_resume",
        "Start a tailored resume draft for one job. The person reviews every edit.",
        JobArgs,
    ),
    ToolDef(
        "hide_from_employer",
        "Hide the person's profile from one employer, by its domain.",
        HideArgs,
    ),
    ToolDef(
        "set_visibility",
        "Make the person's profile visible to employers, or hidden from all of them.",
        VisibilityArgs,
    ),
    ToolDef(
        "give_feedback",
        "Save a match, dismiss it, or mark it 'not for me'.",
        FeedbackArgs,
    ),
]
TOOL_NAMES = [t.name for t in TOOLS]
_BY_NAME = {t.name: t for t in TOOLS}


def specs() -> list[ToolSpec]:
    return [t.spec() for t in TOOLS]


# --- outcomes ----------------------------------------------------------------------


@dataclass(frozen=True)
class ToolOutcome:
    ok: bool
    result: Any = None
    error: str | None = None

    def as_json(self) -> dict[str, Any]:
        if self.ok:
            return {"ok": True, "result": self.result}
        return {"ok": False, "error": self.error}


class ToolFailure(Exception):
    """A tool could not do what was asked; the message is shown to the model and the person."""


class ToolBox(Protocol):
    def specs(self) -> list[ToolSpec]: ...

    async def run(self, name: str, arguments: dict[str, Any]) -> ToolOutcome: ...


Handler = Callable[[Any], Awaitable[Any]]


class BaseToolBox:
    """Validates arguments, dispatches to ``tool_<name>``, and turns failures into outcomes."""

    def specs(self) -> list[ToolSpec]:
        return specs()

    async def run(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        definition = _BY_NAME.get(name)
        if definition is None:
            return ToolOutcome(False, error=f"There is no tool called {name!r}.")
        try:
            args = definition.args.model_validate(arguments)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                for e in exc.errors()[:5]
            )
            return ToolOutcome(False, error=f"Bad arguments: {problems}")
        handler: Handler = getattr(self, f"tool_{name}")
        try:
            return ToolOutcome(True, result=await handler(args))
        except ToolFailure as exc:
            return ToolOutcome(False, error=str(exc))
        except AppError as exc:
            return ToolOutcome(False, error=exc.message)
        except Exception as exc:
            logger.exception("agent tool failed", extra={"tool": name})
            return ToolOutcome(False, error=f"The {name} tool failed: {type(exc).__name__}.")


# --- views -------------------------------------------------------------------------


def job_view(job: JobRecord) -> dict[str, Any]:
    salary = None
    if job.salary_min or job.salary_max:
        salary = {"min": job.salary_min, "max": job.salary_max, "currency": job.salary_currency}
    return {
        "job_id": str(job.id),
        "title": job.title,
        "company": job.company.name,
        "company_domain": job.company.domain,
        "locations": job.locations,
        "work_mode": job.work_mode.value if job.work_mode else None,
        "seniority": job.seniority.value if job.seniority else None,
        "salary": salary,
        "summary": job.summary,
        "url": job.url,
        "open": job.closed_at is None,
    }


def match_view(match: MatchRecord, job: JobRecord | None) -> dict[str, Any]:
    return {
        "match_id": str(match.id),
        "job_id": str(match.job_id),
        "title": job.title if job else None,
        "company": job.company.name if job else None,
        "status": "kept" if match.status is MatchStatus.KEPT else "set_aside",
        "label": match.label.value if match.label else None,
        "headline_reason": match.headline_reason,
    }


def explanation_view(match: MatchRecord, job: JobRecord | None) -> dict[str, Any]:
    return {
        **match_view(match, job),
        "reasons": match.reasons,
        "gaps": match.gaps,
        "to_check": match.to_check,
        "set_aside_reason": match.ruled_out_reason,
    }


# --- the database implementation ---------------------------------------------------


@dataclass
class DbToolBox(BaseToolBox):
    """Tools for one signed-in person, in the turn's session."""

    session: AsyncSession
    user_id: uuid.UUID
    profile_id: uuid.UUID | None
    memory_result: ports.MemoryResult = field(default_factory=ports.MemoryResult)

    def _profile(self) -> uuid.UUID:
        if self.profile_id is None:
            raise ToolFailure("You have no profile yet. Upload a resume first.")
        return self.profile_id

    async def _own_match(
        self, match_id: uuid.UUID | None, job_id: uuid.UUID | None = None
    ) -> MatchRecord:
        profile_id = self._profile()
        for status in (MatchStatus.KEPT, MatchStatus.RULED_OUT):
            offset = 0
            while True:
                page = await matching_service.list_matches(
                    self.session, profile_id, status=status, limit=200, offset=offset
                )
                for match in page:
                    if match.id == match_id or (job_id is not None and match.job_id == job_id):
                        return match
                if len(page) < 200:
                    break
                offset += 200
        if job_id is not None:
            raise ToolFailure("That job has no stored match for you.")
        raise ToolFailure("No such match for you.")

    async def _job(self, job_id: uuid.UUID) -> JobRecord | None:
        jobs = await jobs_service.get_many(self.session, [job_id])
        return jobs[0] if jobs else None

    async def tool_remember(self, args: RememberArgs) -> dict[str, Any]:
        result = self.memory_result
        if not result.ok:
            raise ToolFailure(f"Memory could not run on this message: {result.error}")
        return {"learned": result.learned, "clarify": result.clarify}

    async def tool_get_profile(self, args: NoArgs) -> dict[str, Any]:
        profile = await people_service.get_profile(self.session, self._profile())
        rules = await people_service.list_active_preferences(self.session, profile.id)
        blocked = await people_service.list_blocked_domains(self.session, profile.id)
        return {
            "headline": profile.headline,
            "current_title": profile.current_title,
            "current_company": profile.current_company,
            "location": profile.location,
            "years_experience": profile.years_experience,
            "seniority": profile.seniority.value if profile.seniority else None,
            "skills": [s.name for s in profile.skills[:25]],
            "visibility": profile.visibility.value,
            "hidden_from": blocked,
            "rules": [
                {
                    "id": str(r.id),
                    "kind": r.kind.value,
                    "dimension": r.dimension.value,
                    "statement": r.statement,
                }
                for r in rules
            ],
        }

    async def tool_search_jobs(self, args: SearchJobsArgs) -> dict[str, Any]:
        blocked = (
            await people_service.list_blocked_domains(self.session, self.profile_id)
            if self.profile_id
            else []
        )
        try:
            filters = JobSearchFilters(
                work_modes=args.work_modes,
                countries=[c.upper() for c in args.countries],
                seniorities=args.seniorities,
                exclude_company_domains=blocked,
            )
        except ValidationError as exc:
            raise ToolFailure(f"Bad filters: {exc.errors()[0]['msg']}") from exc
        hits = await jobs_service.search(
            self.session, query=args.query, filters=filters, limit=args.limit
        )
        return {"jobs": [job_view(h.job) for h in hits], "count": len(hits)}

    async def tool_get_matches(self, args: GetMatchesArgs) -> dict[str, Any]:
        profile_id = self._profile()
        status = {"kept": MatchStatus.KEPT, "set_aside": MatchStatus.RULED_OUT, "all": None}[
            args.status
        ]
        matches = await matching_service.list_matches(
            self.session, profile_id, status=status, limit=args.limit
        )
        jobs = {
            j.id: j for j in await jobs_service.get_many(self.session, [m.job_id for m in matches])
        }
        return {"matches": [match_view(m, jobs.get(m.job_id)) for m in matches]}

    async def tool_explain_match(self, args: ExplainArgs) -> dict[str, Any]:
        match = await self._own_match(args.match_id, args.job_id)
        return explanation_view(match, await self._job(match.job_id))

    async def tool_find_matches(self, args: NoArgs) -> dict[str, Any]:
        profile_id = self._profile()
        # L3: the model cannot spend past the person's own daily limits.
        await quotas.spend(self.session, "match_run", user_id=self.user_id)
        run_id = await ports.start_match_run(self.session, profile_id)
        return {
            "run_id": str(run_id),
            "state": "queued",
            "when_done": "the person gets a notification with the counts",
        }

    async def tool_tailor_resume(self, args: JobArgs) -> dict[str, Any]:
        profile_id = self._profile()
        if await self._job(args.job_id) is None:
            raise ToolFailure("No such job.")
        await quotas.spend(self.session, "tailoring_draft", user_id=self.user_id)  # L3
        return await ports.tailoring().create_draft(
            self.session, profile_id=profile_id, job_id=args.job_id
        )

    async def tool_hide_from_employer(self, args: HideArgs) -> dict[str, Any]:
        blocked = await ports.add_block(self.session, self._profile(), args.domain)
        return {"hidden_from": blocked}

    async def tool_set_visibility(self, args: VisibilityArgs) -> dict[str, Any]:
        await ports.set_visibility(self.session, self._profile(), args.visibility)
        return {"visibility": args.visibility.value}

    async def tool_give_feedback(self, args: FeedbackArgs) -> dict[str, Any]:
        match = await self._own_match(args.match_id)
        await ports.record_feedback(
            self.session,
            match_id=match.id,
            actor_id=self.user_id,
            action=MatchFeedbackAction(args.action),
            reason=args.reason,
        )
        return {"match_id": str(match.id), "action": args.action}
