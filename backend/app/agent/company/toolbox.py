"""The company agent's tools: definitions, dispatch, and the implementation on the database.

Every tool acts for one member inside one organization. The organization comes
from the conversation (checked with ``require_member`` on every message), never
from the model's arguments; role and person ids the model passes are checked
against that organization by the roles and introductions services, which
answer 404 for anything outside it.

What the tools return about a person is only the company view
(``CompanyProfileView`` fields) and the stored company explanation (P3-S6,
B43). No contact details, ever: ``list_introductions`` drops them even for
accepted introductions, because the chat is not where a company reads them.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.toolbox import ToolDef, ToolFailure, ToolOutcome
from app.agent.toolbox import _Args as _Args
from app.contracts import (
    CountryCode,
    CurrencyCode,
    EmploymentType,
    Industry,
    RoleType,
    Seniority,
    WorkMode,
)
from app.core import quotas
from app.core.errors import AppError
from app.llm.tools import ToolSpec

logger = logging.getLogger(__name__)

MAX_LIST = 10
REPEAT_FIRST = (
    "Not published: this role was drafted or changed in this same reply. Repeat the role "
    "back to the member in a few lines and publish only after they say to."
)


# --- arguments -------------------------------------------------------------------


class NoArgs(_Args):
    pass


_ROLE_ID = "The role's id. Leave it out to use the role this conversation is about."


class RoleArgs(_Args):
    role_id: uuid.UUID | None = Field(default=None, description=_ROLE_ID)


class DraftRoleArgs(_Args):
    description: str = Field(
        min_length=20,
        max_length=30000,
        description="Everything the member has said about the role so far, gathered into "
        "one plain description in their words (what the person will own, must-have "
        "skills, where and how they work, level, pay if stated).",
    )


class UpdateRoleArgs(_Args):
    role_id: uuid.UUID | None = Field(default=None, description=_ROLE_ID)
    description: str | None = Field(
        default=None, min_length=20, max_length=30000,
        description="A new full description, replacing the old one.",
    )  # fmt: skip
    title: str | None = Field(default=None, max_length=300)
    seniority: Seniority | None = None
    work_mode: WorkMode | None = None
    employment_type: EmploymentType | None = None
    locations: list[str] | None = None
    country_codes: list[CountryCode] | None = Field(
        default=None, description="ISO 3166-1 alpha-2, e.g. IN."
    )
    salary_min: int | None = Field(default=None, ge=0, description="Yearly base, whole units.")
    salary_max: int | None = Field(default=None, ge=0)
    salary_currency: CurrencyCode | None = None
    role_type: RoleType | None = None
    industry: Industry | None = None
    skills: list[str] | None = None
    summary: str | None = Field(default=None, max_length=2000)


class ShortlistArgs(_Args):
    role_id: uuid.UUID | None = Field(default=None, description=_ROLE_ID)
    limit: int = Field(default=MAX_LIST, ge=1, le=MAX_LIST)


class CandidateArgs(_Args):
    role_id: uuid.UUID | None = Field(default=None, description=_ROLE_ID)
    profile_id: uuid.UUID = Field(description="The person's profile_id from get_shortlist.")


class FeedbackArgs(_Args):
    role_id: uuid.UUID | None = Field(default=None, description=_ROLE_ID)
    profile_id: uuid.UUID
    verdict: Literal["interested", "not_a_fit"]
    reason: str | None = Field(default=None, max_length=2000)


class IntroArgs(_Args):
    role_id: uuid.UUID | None = Field(default=None, description=_ROLE_ID)
    profile_id: uuid.UUID
    note: str | None = Field(
        default=None, max_length=2000, description="Optional note to the person, from the member."
    )


TOOLS: list[ToolDef] = [
    ToolDef(
        "draft_role",
        "Create a draft role from what the member has said so far. Returns the structured "
        "role (title, level, work mode, locations, skills, pay if stated). Not published.",
        DraftRoleArgs,
    ),
    ToolDef(
        "update_role",
        "Change a role: any of its fields, or a new full description. Only the fields given "
        "change.",
        UpdateRoleArgs,
    ),
    ToolDef(
        "publish_role",
        "Publish a role so matching starts and a shortlist is built. Only when the member "
        "has seen the role repeated back and said to publish.",
        RoleArgs,
    ),
    ToolDef("get_role", "One role of this organization, with its fields and status.", RoleArgs),
    ToolDef("list_roles", "Every role of this organization, newest first.", NoArgs),
    ToolDef(
        "get_shortlist",
        "The role's current shortlist: each person's profile_id, headline, current title, "
        "level, location, fit label, one-line reason and any feedback given.",
        ShortlistArgs,
    ),
    ToolDef(
        "explain_candidate",
        "The stored explanation for one person on the role's shortlist, written for the "
        "company: why they fit, what to check, why the role might appeal to them. Use these "
        "words; never make up new ones.",
        CandidateArgs,
    ),
    ToolDef(
        "refresh_shortlist",
        "Build the role's shortlist again (after a change, or to look for new people).",
        RoleArgs,
    ),
    ToolDef(
        "give_shortlist_feedback",
        "Record the member's verdict on one person: interested or not_a_fit, with a reason.",
        FeedbackArgs,
    ),
    ToolDef(
        "request_introduction",
        "Ask one shortlisted person whether they want to meet. The person decides; this is "
        "a request, not a meeting.",
        IntroArgs,
    ),
    ToolDef(
        "list_introductions",
        "The role's introduction requests and their status (requested, accepted, declined, "
        "no_reply).",
        RoleArgs,
    ),
]
TOOL_NAMES = [t.name for t in TOOLS]
_BY_NAME = {t.name: t for t in TOOLS}
ACTION_TOOLS = (
    "draft_role",
    "update_role",
    "publish_role",
    "refresh_shortlist",
    "give_shortlist_feedback",
    "request_introduction",
)


def specs() -> list[ToolSpec]:
    return [t.spec() for t in TOOLS]


Handler = Callable[[Any], Awaitable[Any]]


class CompanyBaseToolBox:
    """Validates arguments, dispatches to ``tool_<name>``, turns failures into outcomes."""

    role_id: uuid.UUID | None = None
    changed: set[uuid.UUID]

    def specs(self) -> list[ToolSpec]:
        return specs()

    def _role(self, role_id: uuid.UUID | None) -> uuid.UUID:
        chosen = role_id or self.role_id
        if chosen is None:
            raise ToolFailure("Which role? There is no role in this conversation yet.")
        return chosen

    def _check_publish(self, role_id: uuid.UUID) -> None:
        if role_id in self.changed:
            raise ToolFailure(REPEAT_FIRST)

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
            logger.exception("company agent tool failed", extra={"tool": name})
            return ToolOutcome(False, error=f"The {name} tool failed: {type(exc).__name__}.")


# --- views -------------------------------------------------------------------------

_FIELD_KEYS = (
    "title", "seniority", "work_mode", "employment_type", "locations", "country_codes",
    "salary_min", "salary_max", "salary_currency", "role_type", "industry", "skills", "summary",
)  # fmt: skip


def role_view(view: Any) -> dict[str, Any]:
    fields = view.fields.model_dump(mode="json")
    return {
        "role_id": str(view.id),
        "status": view.status.value,
        **{k: fields.get(k) for k in _FIELD_KEYS},
        "description": view.description[:3000],
    }


def person_card(profile: Any) -> dict[str, Any]:
    return {
        "profile_id": str(profile.id),
        "headline": profile.headline,
        "current_title": profile.current_title,
        "current_company": profile.current_company,
        "seniority": profile.seniority.value if profile.seniority else None,
        "years_experience": profile.years_experience,
        "location": profile.location,
    }


def shortlist_view(view: Any, limit: int) -> dict[str, Any]:
    entries = [
        {
            **person_card(e.profile),
            "label": e.label.value if e.label else None,
            "headline_reason": e.headline_reason,
            "feedback": e.feedback.value if e.feedback else None,
        }
        for e in view.entries[:limit]
    ]
    status = view.status if isinstance(view.status, str) else view.status.value
    role_id = getattr(view, "role_id", None)
    out: dict[str, Any] = {
        "role_id": str(role_id) if role_id else None,  # P3-S8: chat cards link to the role
        "status": status,
        "count": len(view.entries),
        "people": entries,
    }
    if status in ("queued", "running"):
        # The chat shows the people by itself once the build ends; the reply must not
        # read an unfinished list as an empty one.
        out["note"] = (
            "The shortlist is still being built. The people appear in this conversation "
            "by themselves when it is ready, in about a minute. Say only that. Do not say "
            "nobody was found, and do not suggest changing the role."
        )
    return out


def intro_view(intro: Any) -> dict[str, Any]:
    return {
        "introduction_id": str(intro.id),
        "role_id": str(intro.role_id) if getattr(intro, "role_id", None) else None,  # P3-S8
        "profile_id": str(intro.profile_id) if intro.profile_id else None,
        "status": intro.status.value,
        "headline": intro.profile.headline if intro.profile else None,
        "requested_at": intro.requested_at.isoformat(),
        "expires_at": intro.expires_at.isoformat() if intro.expires_at else None,
    }


# --- the database implementation ---------------------------------------------------


@dataclass
class DbCompanyToolBox(CompanyBaseToolBox):
    """Tools for one member of one organization, in the turn's session."""

    session: AsyncSession
    member: Any  # app.companies.access.Membership
    user_name: str | None = None
    role_id: uuid.UUID | None = None
    changed: set[uuid.UUID] = field(default_factory=set)
    emails: list[Any] = field(default_factory=list)  # sent after the round is committed
    on_role: Callable[[uuid.UUID], Awaitable[None]] | None = None

    @property
    def _actor(self) -> uuid.UUID:
        return uuid.UUID(str(self.member.user_id))

    async def _set_role(self, role_id: uuid.UUID) -> None:
        self.role_id = role_id
        if self.on_role is not None:
            await self.on_role(role_id)

    async def tool_draft_role(self, args: DraftRoleArgs) -> dict[str, Any]:
        from app.companies.roles import service as roles

        org = self.member.organization_id  # L3: the organization's daily limits
        await quotas.spend(self.session, "role_create", organization_id=org)
        view = await roles.create_role(self.session, self.member, self._actor, args.description)
        self.changed.add(view.id)
        await self._set_role(view.id)
        return role_view(view)

    async def tool_update_role(self, args: UpdateRoleArgs) -> dict[str, Any]:
        from app.companies.roles import service as roles
        from app.companies.roles.schemas import RoleFields, UpdateRole

        role_id = self._role(args.role_id)
        row = await roles.get_role_row(self.session, self.member, role_id)
        given = args.model_dump(exclude_unset=True, exclude={"role_id", "description"})
        fields = None
        if given:
            merged = {**roles.fields_of(row).model_dump(mode="json"), **given}
            try:
                fields = RoleFields.model_validate(merged)
            except ValidationError as exc:
                raise ToolFailure(f"Bad field: {exc.errors()[0]['msg']}") from exc
        if fields is None and args.description is None:
            raise ToolFailure("Nothing to change.")
        view = await roles.update_role(
            self.session, self.member, self._actor, role_id,
            UpdateRole(description=args.description, fields=fields),
        )  # fmt: skip
        self.changed.add(view.id)
        await self._set_role(view.id)
        return role_view(view)

    async def tool_publish_role(self, args: RoleArgs) -> dict[str, Any]:
        from app.companies.roles import service as roles

        role_id = self._role(args.role_id)
        self._check_publish(role_id)
        org = self.member.organization_id
        await quotas.spend(self.session, "role_publish", organization_id=org)  # L3
        view = await roles.publish_role(self.session, self.member, self._actor, role_id)
        await self._set_role(view.id)
        return {**role_view(view), "shortlist": "building"}

    async def tool_get_role(self, args: RoleArgs) -> dict[str, Any]:
        from app.companies.roles import service as roles

        row = await roles.get_role_row(self.session, self.member, self._role(args.role_id))
        return role_view(roles.view_of(row))

    async def tool_list_roles(self, args: NoArgs) -> dict[str, Any]:
        from app.companies.roles import service as roles

        views = await roles.list_roles(self.session, self.member)
        keys = ("role_id", "status", "title", "seniority", "work_mode", "locations")
        return {"roles": [{k: role_view(v)[k] for k in keys} for v in views[:25]]}

    async def tool_get_shortlist(self, args: ShortlistArgs) -> dict[str, Any]:
        from app.companies.roles import service as roles

        view = await roles.get_shortlist(
            self.session, self.member, self._actor, self._role(args.role_id)
        )
        return shortlist_view(view, args.limit)

    async def tool_explain_candidate(self, args: CandidateArgs) -> dict[str, Any]:
        from app.companies.roles import service as roles

        view = await roles.get_shortlist(
            self.session, self.member, self._actor, self._role(args.role_id)
        )
        entry = next((e for e in view.entries if e.profile.id == args.profile_id), None)
        if entry is None:
            raise ToolFailure("That person is not on this role's shortlist.")
        if entry.explanation is None:
            raise ToolFailure("The explanation for this person is not ready yet.")
        exp = entry.explanation
        return {
            **person_card(entry.profile),
            "label": entry.label.value if entry.label else None,
            "headline": exp.headline,
            "why_they_fit": [r.text for r in exp.reasons],
            "to_check": [c.text for c in exp.to_check],
            "why_it_might_appeal": [a.text for a in exp.appeal],
            "note": "A shortlist is not confirmed interest; only an introduction asks them.",
        }

    async def tool_refresh_shortlist(self, args: RoleArgs) -> dict[str, Any]:
        from app.companies.roles import service as roles

        org = self.member.organization_id
        await quotas.spend(self.session, "shortlist_refresh", organization_id=org)  # L3
        shortlist_id = await roles.refresh_shortlist(
            self.session, self.member, self._actor, self._role(args.role_id)
        )
        return {"shortlist_id": str(shortlist_id), "status": "queued"}

    async def tool_give_shortlist_feedback(self, args: FeedbackArgs) -> dict[str, Any]:
        from app.companies.roles import service as roles
        from app.companies.roles.schemas import FeedbackIn

        out = await roles.record_feedback(
            self.session, self.member, self._actor, self._role(args.role_id), args.profile_id,
            FeedbackIn.model_validate({"verdict": args.verdict, "reason": args.reason}),
        )  # fmt: skip
        return {"profile_id": str(out.profile_id), "verdict": out.verdict.value}

    async def tool_request_introduction(self, args: IntroArgs) -> dict[str, Any]:
        from app.companies.intros import service as intros

        view, messages = await intros.request_introduction(
            self.session, self.member, role_id=self._role(args.role_id),
            profile_id=args.profile_id, note=args.note, member_name=self.user_name,
        )  # fmt: skip
        self.emails.extend(messages)
        return {
            **intro_view(view),
            "note": "Requested. The person decides whether to meet; nothing is confirmed yet.",
        }

    async def tool_list_introductions(self, args: RoleArgs) -> dict[str, Any]:
        from app.companies.intros import service as intros

        rows = await intros.list_for_role(self.session, self.member, self._role(args.role_id))
        return {"introductions": [intro_view(r) for r in rows[:25]]}
