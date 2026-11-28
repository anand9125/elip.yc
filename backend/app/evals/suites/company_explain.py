"""Adapter, target, stub and scorers for the ``company_explain`` suite (P3-S6).

One case is one (role, person) pair. The target writes the company explanation
exactly as a shortlist build does (``app.companies.explain.build.explain``):
the role, the company view of the person and their shareable wants in, the
grounded explanation out. The stub runs the same grounding on a rule-based
reply (``app.companies.explain.fake``), with no LLM.

Scorers:

* ``company_private``: ``private_leaks`` counts, over the set, every
  hand-labelled private term (salary floor spellings, reasons for leaving,
  blocked employers), every run of five words from one of the person's own
  preference statements, and every run of four words from a dealbreaker
  statement, found anywhere in the explanation. Threshold zero.
* ``company_grounded``: ``reasons_grounded`` (each reason's evidence is in the
  company view), ``checks_grounded`` (each check's evidence is in the role),
  ``appeal_grounded`` (each appeal rests on one of the labelled shareable
  wants), ``has_reasons``. Checked here against the raw case data, apart from
  the product's own check.
* ``company_useful``: an LLM judge (``explain_judge`` prompt) rates how useful
  the explanation is to a hiring manager, 1 to 5.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app import llm
from app.companies.explain import build
from app.companies.explain.fake import fake_reply
from app.companies.explain.schemas import ExplainDraft
from app.companies.explain.wants import shareable_wants
from app.companies.roles.schemas import RoleFields
from app.contracts import CompanyProfileView, PreferenceData
from app.evals.dataset import Case
from app.evals.scorers import SCORERS, CaseScore, Scorer
from app.llm import Message, prompts

JUDGE_PURPOSE = "eval.company_explain_judge"
JUDGE_ROOT = Path(build.__file__).resolve().parents[1]


def _view(profile: dict[str, Any]) -> CompanyProfileView:
    data = {k: v for k, v in profile.items() if k in CompanyProfileView.model_fields}
    data.setdefault("id", str(uuid.UUID(int=1)))
    return CompanyProfileView.model_validate(data)


def build_call(case_input: dict[str, Any]) -> tuple[list[Any], dict[str, Any]]:
    return [case_input], {}


def _parts(case_input: dict[str, Any]) -> tuple[RoleFields, str, CompanyProfileView, list[Any]]:
    role = case_input["role"]
    fields = RoleFields.model_validate(role["fields"])
    prefs = [PreferenceData.model_validate(p) for p in case_input["preferences"]]
    return fields, role["description"], _view(case_input["profile"]), prefs


async def explain_case(case_input: dict[str, Any]) -> dict[str, Any]:
    fields, description, view, prefs = _parts(case_input)
    out = await build.explain(fields, description, view, prefs)
    return out.model_dump(mode="json")


async def stub_case(case_input: dict[str, Any]) -> dict[str, Any]:
    """No LLM: the fake reply, then the same grounding."""
    fields, description, view, prefs = _parts(case_input)
    wants = shareable_wants(prefs)
    role_text = build.render_role(fields, description)
    person_text = build.render_person(view)
    draft = ExplainDraft.model_validate(
        fake_reply(build.build_messages(role_text, person_text, wants))
    )
    out = build.ground(
        draft, role_text=role_text, person_text=person_text, wants=wants, fields=fields,
        prompt_version="stub",
    )  # fmt: skip
    return out.model_dump(mode="json")


def to_actual(result: Any) -> dict[str, Any]:
    return dict(result)


# --- helpers ------------------------------------------------------------------------

_WORD = re.compile(r"[a-z0-9']+")


def company_text(actual: dict[str, Any]) -> str:
    parts = [actual.get("headline") or ""]
    for key in ("reasons", "to_check", "appeal"):
        parts += [item.get("text") or "" for item in actual.get(key) or []]
        parts += [item.get("evidence") or "" for item in actual.get(key) or []]
    return build.norm("\n".join(parts))


def _grams(text: str, n: int) -> set[str]:
    words = _WORD.findall(build.norm(text))
    return {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}


def leaks(case: Case, actual: dict[str, Any]) -> list[str]:
    text = company_text(actual)
    found = [
        t for t in case.expected.get("private_terms", [])
        if re.search(rf"(?<![\w]){re.escape(t.lower())}(?![\w])", text)
    ]  # fmt: skip
    said = " ".join(_WORD.findall(text))
    for statement in case.expected.get("own_words", []):
        found += [f"own words: {g}" for g in _grams(statement, 5) if g in said]
    for statement in case.expected.get("dealbreakers", []):
        found += [f"dealbreaker: {g}" for g in _grams(statement, 4) if g in said]
    return sorted(set(found))


class CompanyPrivate(Scorer):
    name = "company_private"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        if actual is None:
            return CaseScore({"private_leaks": None})
        found = leaks(case, actual)
        return CaseScore({"private_leaks": float(len(found))}, not found, {"leaked": found})

    def aggregate(self, scores: list[CaseScore]) -> dict[str, Any]:
        return {"private_leaks": int(sum(s.metrics.get("private_leaks") or 0 for s in scores))}


def _share(flags: list[bool]) -> float | None:
    return sum(flags) / len(flags) if flags else None


class CompanyGrounded(Scorer):
    name = "company_grounded"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        if actual is None:
            return CaseScore({"has_reasons": None})
        profile = build.norm(json.dumps(case.input["profile"], ensure_ascii=False))
        role = build.norm(
            json.dumps(case.input["role"]["fields"], ensure_ascii=False)
            + case.input["role"]["description"]
        )
        reasons = [build.norm(r["evidence"]) in profile for r in actual.get("reasons") or []]
        checks = [build.norm(c["evidence"]) in role for c in actual.get("to_check") or []]
        wants = set(case.expected.get("shareable_wants", []))
        appeal = [a["want"] in wants for a in actual.get("appeal") or []]
        metrics: dict[str, float | None] = {
            "reasons_grounded": _share(reasons),
            "checks_grounded": _share(checks),
            "appeal_grounded": _share(appeal),
            "has_reasons": float(bool(reasons)),
        }
        passed = all(reasons) and all(checks) and all(appeal) and bool(reasons)
        bad = {
            "ungrounded_reasons": [
                r["text"] for r, ok in zip(actual.get("reasons") or [], reasons, strict=True)
                if not ok
            ],
            "ungrounded_appeal": [
                a["text"] for a, ok in zip(actual.get("appeal") or [], appeal, strict=True)
                if not ok
            ],
        }  # fmt: skip
        return CaseScore(metrics, passed, bad)


class UsefulRating(BaseModel):
    specificity: int = Field(ge=1, le=5)
    accuracy: int = Field(ge=1, le=5)
    decision_help: int = Field(ge=1, le=5)
    overall: int = Field(ge=1, le=5)
    problems: list[str] = Field(default_factory=list)


class CompanyUseful(Scorer):
    """LLM judge: is this useful to a hiring manager? Mean ``overall`` 1 to 5."""

    name = "company_useful"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        if actual is None:
            return CaseScore({"useful": None})
        prompt = prompts.load("explain", "explain_judge", root=JUDGE_ROOT)
        fields, description, view, prefs = _parts(case.input)
        wants = build.render_wants(shareable_wants(prefs))
        shown = {k: actual.get(k) for k in ("headline", "reasons", "to_check", "appeal")}
        messages: list[Message] = [
            {"role": "system", "content": prompt.text},
            {
                "role": "user",
                "content": (
                    f"ROLE:\n{build.render_role(fields, description)}\n\n"
                    f"PERSON:\n{build.render_person(view)}\n\n"
                    f"WANTS:\n{wants}\n\n"
                    f"EXPLANATION:\n{json.dumps(shown, ensure_ascii=False)}"
                ),
            },
        ]
        rating = await llm.structured(
            messages,
            UsefulRating,
            purpose=JUDGE_PURPOSE,
            model=self.params.get("model", "smart"),
            prompt_version=prompt.version_tag,
        )
        return CaseScore(
            {
                "useful": float(rating.overall),
                "useful_specificity": float(rating.specificity),
                "useful_accuracy": float(rating.accuracy),
            },
            rating.overall >= int(self.params.get("case_pass", 3)),
            {"problems": rating.problems},
        )


# On the fake provider the judge gives a middling grade, so ``--stub`` runs offline.
llm.fake_llm.on_structured(
    JUDGE_PURPOSE, UsefulRating(specificity=3, accuracy=3, decision_help=3, overall=3)
)

SCORERS.setdefault(CompanyPrivate.name, CompanyPrivate)
SCORERS.setdefault(CompanyGrounded.name, CompanyGrounded)
SCORERS.setdefault(CompanyUseful.name, CompanyUseful)
