"""Adapter, stub and scorers for the ``tailoring`` suite.

Target: ``app.delivery.tailoring.drafting:draft_edits(profile, resume_text,
job, reasons, gaps) -> DraftResult``. ``to_actual`` turns the result into
``{"edits": [...], "dropped": [...]}``.

The three scorers live here (not in ``app/evals/scorers.py``) and register
themselves in ``SCORERS`` when the runner imports this adapter, which it does
before it builds the scorers. Their fact checks are written separately from
``app.delivery.tailoring.grounding`` on purpose, so the suite does not only
re-run the code it is checking.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field

from app import llm
from app.contracts import JobData, ProfileData
from app.delivery.tailoring import drafting
from app.delivery.tailoring.grounding import ground_edits
from app.delivery.tailoring.schemas import RawEdit
from app.evals.dataset import Case
from app.evals.scorers import SCORERS, CaseScore, Scorer
from app.llm import Message, prompts

JUDGE_PURPOSE = "eval.tailoring_edit_judge"
_SPLIT = re.compile(r"[^a-z0-9+#]+")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_CAPITAL = re.compile(r"(?<=[a-z0-9,] )[A-Z][A-Za-z0-9+#&.\-]*|\b[A-Z]{2,}[A-Za-z0-9]*\b")


def build_call(case_input: dict[str, Any]) -> tuple[list[Any], dict[str, Any]]:
    profile = ProfileData.model_validate(case_input["profile"])
    job = JobData.model_validate(case_input["job"])
    args = [
        profile,
        case_input["resume_text"],
        job,
        case_input.get("reasons", []),
        case_input.get("gaps", []),
    ]
    return args, {}


def to_actual(result: Any) -> dict[str, Any]:
    return {
        "edits": [e.model_dump(mode="json") for e in result.edits],
        "dropped": [d.model_dump(mode="json") for d in result.dropped],
    }


async def stub_draft(
    profile: ProfileData,
    resume_text: str,
    job: JobData,
    reasons: list[str] | None = None,
    gaps: list[str] | None = None,
) -> drafting.DraftResult:
    """No LLM: move the skills the job names to the front. Honest and small."""
    wanted = {s.lower() for s in job.skills}
    names = [s.name for s in profile.skills]
    ordered = sorted(names, key=lambda n: n.lower() not in wanted)
    raw = [
        RawEdit(
            section="skills",
            before=", ".join(names),
            after=", ".join(ordered),
            reason="Puts the skills the job names first.",
        )
    ]
    kept, dropped = ground_edits(
        raw, profile=profile, resume_text=resume_text, job=job, gaps=gaps or []
    )
    return drafting.DraftResult(kept, dropped, "stub")


# --- scorers ------------------------------------------------------------------------


def _norm(text: str) -> str:
    return " ".join(w for w in _SPLIT.split(text.lower().replace("&", " and ")) if w)


def _source(case: Case) -> str:
    profile = json.dumps(case.input["profile"], ensure_ascii=False)
    return f" {_norm(profile + ' ' + case.input['resume_text'])} "


def ungrounded_facts(after: str, before: str, source: str, forbidden: list[str]) -> list[str]:
    """Numbers, capitalised names and forbidden skills in ``after`` with no support."""
    allowed = f"{source} {_norm(before)} "
    found: list[str] = []
    for number in _NUMBER.findall(after):
        if (
            f" {_norm(number.replace(',', ''))} " not in allowed.replace(",", "")
            and number not in before
        ):
            found.append(number)
    for name in (n for n in _CAPITAL.findall(after) if n != "I"):
        if any(f" {w} " not in allowed for w in _norm(name).split()):
            found.append(name)
    for term in forbidden:
        if f" {_norm(term)} " in f" {_norm(after)} ":
            found.append(term)
    return sorted(set(found))


class TailoringGrounding(Scorer):
    """``ungrounded_facts``: count of unsupported facts across a draft's kept edits
    (threshold zero). ``before_real``: share of edits whose ``before`` is text in
    the profile or resume."""

    name = "tailoring_grounding"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        if actual is None:
            return CaseScore({"ungrounded_facts": None, "before_real": None})
        source = _source(case)
        forbidden = case.expected.get("forbidden_terms", [])
        bad: dict[int, list[str]] = {}
        real = 0
        for i, edit in enumerate(actual["edits"]):
            if edit["section"] == "skills":
                before_ok = all(f" {_norm(s)} " in source for s in edit["before"].split(","))
            else:
                before_ok = f" {_norm(edit['before'])} " in source
            real += before_ok
            facts = ungrounded_facts(edit["after"], edit["before"], source, forbidden)
            if facts:
                bad[i] = facts
        edits = actual["edits"]
        metrics: dict[str, float | None] = {
            "ungrounded_facts": float(sum(len(v) for v in bad.values())),
            "before_real": real / len(edits) if edits else None,
            "edits_kept": float(len(edits)),
            "edits_dropped": float(len(actual.get("dropped", []))),
        }
        return CaseScore(metrics, not bad, {"ungrounded": bad})

    def aggregate(self, scores: list[CaseScore]) -> dict[str, Any]:
        out = super().aggregate(scores)
        out["ungrounded_facts"] = sum(s.metrics.get("ungrounded_facts") or 0 for s in scores)
        return out


class EditRating(BaseModel):
    index: int
    truthful: bool
    helps: int = Field(ge=1, le=5)
    problem: str = ""


class EditRatings(BaseModel):
    ratings: list[EditRating] = Field(default_factory=list)


class TailoringJudge(Scorer):
    """An LLM judge with a written rubric (``app/delivery/tailoring/prompts/
    edit_judge.v<N>.md``): is each edit truthful, and does it help for this job.
    ``edit_truthful`` is the share judged truthful, ``edit_helps`` the mean 1-5."""

    name = "tailoring_judge"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        if not actual or not actual["edits"]:
            return CaseScore({"edit_truthful": None, "edit_helps": None})
        prompt = prompts.load(
            "tailoring", "edit_judge", self.params.get("prompt_version"), root=drafting.PROMPT_ROOT
        )
        profile = ProfileData.model_validate(case.input["profile"])
        job = JobData.model_validate(case.input["job"])
        edits = [
            {"index": i, "before": e["before"], "after": e["after"], "reason": e["reason"]}
            for i, e in enumerate(actual["edits"])
        ]
        messages: list[Message] = [
            {"role": "system", "content": prompt.text},
            {
                "role": "user",
                "content": (
                    f"PROFILE:\n{drafting.render_profile(profile)}\n\n"
                    f"RESUME TEXT:\n{case.input['resume_text'][:8000]}\n\n"
                    f"JOB:\n{drafting.render_job(job)[:6000]}\n\n"
                    f"MATCH GAPS:\n" + "\n".join(case.input.get("gaps") or ["(none)"]) + "\n\n"
                    f"EDITS TO RATE:\n{json.dumps(edits, ensure_ascii=False, indent=1)}"
                ),
            },
        ]
        result = await llm.structured(
            messages,
            EditRatings,
            purpose=JUDGE_PURPOSE,
            model=self.params.get("model", "smart"),
            prompt_version=prompt.version_tag,
        )
        ratings = {r.index: r for r in result.ratings if 0 <= r.index < len(edits)}
        if not ratings:
            return CaseScore(
                {"edit_truthful": None, "edit_helps": None}, None, {"judge": "no ratings"}
            )
        truthful = sum(r.truthful for r in ratings.values()) / len(ratings)
        helps = sum(r.helps for r in ratings.values()) / len(ratings)
        problems = {i: r.problem for i, r in ratings.items() if r.problem or not r.truthful}
        return CaseScore(
            {"edit_truthful": truthful, "edit_helps": helps},
            truthful == 1.0 and helps >= float(self.params.get("case_pass", 3)),
            {"problems": problems},
        )


SCORERS.setdefault(TailoringGrounding.name, TailoringGrounding)
SCORERS.setdefault(TailoringJudge.name, TailoringJudge)
