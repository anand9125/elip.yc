"""Scorers: each turns (case, actual output) into per-case metrics, then aggregates them.

A scorer is a class with ``name``, ``async score(case, actual) -> CaseScore``
and ``aggregate(scores) -> dict``. Per-case metric values are numbers (or
None when the metric does not apply to that case); the default aggregate is
the mean of each metric over the cases where it applies. A scorer may also
say whether the case passed (``CaseScore.passed``); a case passes when every
scorer that has an opinion says it passed.

Registered by name in :data:`SCORERS`; a suite lists them with params.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, ClassVar

from pydantic import BaseModel, Field

from app import llm
from app.evals.dataset import Case
from app.llm import prompts
from app.llm.types import Message

Number = int | float


@dataclass
class CaseScore:
    metrics: dict[str, Number | None] = field(default_factory=dict)
    passed: bool | None = None
    details: dict[str, Any] = field(default_factory=dict)


class Scorer:
    name: ClassVar[str]

    def __init__(self, **params: Any) -> None:
        self.params = params

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        raise NotImplementedError

    def aggregate(self, scores: list[CaseScore]) -> dict[str, Any]:
        return mean_metrics(scores)


def mean_metrics(scores: list[CaseScore]) -> dict[str, Any]:
    sums: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for score in scores:
        for key, value in score.metrics.items():
            if value is not None:
                sums[key] += float(value)
                counts[key] += 1
    return {key: round(sums[key] / counts[key], 4) for key in sorted(sums)}


# --- text helpers ------------------------------------------------------------------


def norm(value: Any) -> str:
    """Lower case, white space collapsed, light punctuation stripped at the ends."""
    return re.sub(r"\s+", " ", str(value)).strip().strip(".,;:").lower()


def _set(values: Any) -> set[str]:
    return {norm(v) for v in values or [] if v is not None and norm(v)}


def f1(expected: set[Any], actual: set[Any]) -> float:
    if not expected and not actual:
        return 1.0
    if not expected or not actual:
        return 0.0
    hit = len(expected & actual)
    if hit == 0:
        return 0.0
    precision, recall = hit / len(actual), hit / len(expected)
    return 2 * precision * recall / (precision + recall)


def fuzzy_recall(expected: set[str], actual: set[str]) -> float | None:
    """Share of expected items found in ``actual``; an item matches when one contains the other."""
    if not expected:
        return None
    found = sum(1 for e in expected if any(e == a or e in a or a in e for a in actual))
    return found / len(expected)


_WORD = re.compile(r"[a-z0-9][a-z0-9+#.\-]*")
_STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "but",
        "by",
        "for",
        "from",
        "has",
        "have",
        "he",
        "her",
        "his",
        "in",
        "into",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "she",
        "that",
        "the",
        "their",
        "them",
        "they",
        "this",
        "to",
        "was",
        "were",
        "will",
        "with",
        "you",
        "your",
        "role",
        "job",
        "team",
        "work",
        "years",
        "year",
        "experience",
        "strong",
        "good",
        "great",
        "both",
        "also",
    ]
)


def content_words(text: str) -> set[str]:
    return {w.strip(".-") for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 2}


def get_path(data: dict[str, Any] | None, path: str) -> Any:
    value: Any = data
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def has_path(data: dict[str, Any], path: str) -> bool:
    value: Any = data
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return False
        value = value[part]
    return True


# --- extraction (job enrichment) --------------------------------------------------


class FieldMatch(Scorer):
    """Field-level scoring for extraction.

    params:
      exact:   fields compared after normalising (strings, enums)
      numeric: fields compared as numbers within ``tolerance`` (relative)
      sets:    list fields scored by F1
      recall:  list fields scored by fuzzy recall (the target may list more)
      case_pass: the share of scored fields a case needs right to pass
    Also counts **invented** values: the label is null/empty and the target
    filled it. That is the "unknown stays unknown" rule.
    """

    name = "field_match"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        p = self.params
        exp, act = case.expected, actual or {}
        metrics: dict[str, Number | None] = {}
        invented = blank = 0
        scored: list[float] = []

        def empty(v: Any) -> bool:
            return v is None or v == [] or v == ""

        for name in p.get("exact", []):
            e, a = exp.get(name), act.get(name)
            ok = (empty(e) and empty(a)) or (not empty(e) and not empty(a) and norm(e) == norm(a))
            metrics[f"{name}_accuracy"] = float(ok)
            scored.append(float(ok))
            if empty(e):
                blank += 1
                invented += int(not empty(a))
        tol = float(p.get("tolerance", 0.01))
        for name in p.get("numeric", []):
            e, a = exp.get(name), act.get(name)
            if empty(e) or empty(a):
                ok = empty(e) and empty(a)
            else:
                assert a is not None
                assert e is not None
                ok = abs(float(a) - float(e)) <= tol * max(abs(float(e)), 1.0)
            metrics[f"{name}_accuracy"] = float(ok)
            scored.append(float(ok))
            if empty(e):
                blank += 1
                invented += int(not empty(a))
        for name in p.get("sets", []):
            e_set, a_set = _set(exp.get(name)), _set(act.get(name))
            value = f1(e_set, a_set)
            metrics[f"{name}_f1"] = round(value, 4)
            scored.append(value)
            if not e_set:
                blank += 1
                invented += int(bool(a_set))
        for name in p.get("recall", []):
            recall = fuzzy_recall(_set(exp.get(name)), _set(act.get(name)))
            metrics[f"{name}_recall"] = None if recall is None else round(recall, 4)
            if recall is not None:
                scored.append(recall)
        accuracy = sum(scored) / len(scored) if scored else None
        metrics["field_accuracy"] = None if accuracy is None else round(accuracy, 4)
        metrics["invented"] = invented
        metrics["blank_fields"] = blank
        passed = accuracy is not None and accuracy >= float(p.get("case_pass", 0.8))
        return CaseScore(metrics, passed if actual is not None else False)

    def aggregate(self, scores: list[CaseScore]) -> dict[str, Any]:
        out = mean_metrics(scores)
        invented = sum(int(s.metrics.get("invented") or 0) for s in scores)
        blank = sum(int(s.metrics.get("blank_fields") or 0) for s in scores)
        out.pop("invented", None)
        out.pop("blank_fields", None)
        out["invented_values"] = invented
        out["invented_rate"] = round(invented / blank, 4) if blank else 0.0
        return out


# --- resume parsing -----------------------------------------------------------------

_PROFILE_SCALARS = (
    "contact.full_name",
    "contact.email",
    "current_title",
    "current_company",
    "location",
    "country",
    "seniority",
)


def _month(value: Any) -> str | None:
    return str(value)[:7] if value else None


class ProfileMatch(Scorer):
    """Accuracy of a parsed profile against the expected one.

    Scalars exact after normalising; ``years_experience`` within ``years_tolerance``;
    experiences matched by (company, title) and scored by F1, with start and
    end month scored on the matched ones; education institutions and skills by F1.
    On a ``partial`` case only the fields present in ``expected`` are scored.
    """

    name = "profile_match"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        exp, act = case.expected, actual or {}
        metrics: dict[str, Number | None] = {}

        def wanted(path: str) -> bool:
            return not case.partial or has_path(exp, path)

        hits = []
        for path in _PROFILE_SCALARS:
            if wanted(path):
                e, a = get_path(exp, path), get_path(act, path)
                ok = (e is None and a is None) or (
                    e is not None and a is not None and norm(e) == norm(a)
                )
                hits.append(float(ok))
        metrics["scalar_accuracy"] = round(sum(hits) / len(hits), 4) if hits else None
        if wanted("years_experience"):
            e, a = exp.get("years_experience"), act.get("years_experience")
            tol = float(self.params.get("years_tolerance", 1.0))
            ok = (e is None and a is None) or (
                e is not None and a is not None and abs(float(a) - float(e)) <= tol
            )
            metrics["years_accuracy"] = float(ok)

        def key(x: dict[str, Any]) -> tuple[str, str]:
            return norm(x.get("company", "")), norm(x.get("title", ""))

        if wanted("experiences"):
            e_exp = {key(x): x for x in exp.get("experiences", [])}
            a_exp = {key(x): x for x in act.get("experiences", [])}
            metrics["experience_f1"] = round(f1(set(e_exp), set(a_exp)), 4)
            dates = []
            for k in set(e_exp) & set(a_exp):
                for name in ("start_date", "end_date"):
                    if not case.partial or name in e_exp[k]:
                        dates.append(
                            float(_month(e_exp[k].get(name)) == _month(a_exp[k].get(name)))
                        )
            metrics["date_accuracy"] = round(sum(dates) / len(dates), 4) if dates else None
        if wanted("education"):
            metrics["education_f1"] = round(
                f1(
                    _set(x.get("institution") for x in exp.get("education", [])),
                    _set(x.get("institution") for x in act.get("education", [])),
                ),
                4,
            )
        if wanted("skills"):
            metrics["skills_f1"] = round(
                f1(
                    _set(x.get("name") for x in exp.get("skills", [])),
                    _set(x.get("name") for x in act.get("skills", [])),
                ),
                4,
            )
        parts = [v for v in metrics.values() if v is not None]
        overall = sum(parts) / len(parts) if parts else None
        metrics["profile_accuracy"] = None if overall is None else round(overall, 4)
        passed = (
            actual is not None
            and overall is not None
            and overall >= float(self.params.get("case_pass", 0.85))
        )
        return CaseScore(metrics, passed)


class ProfileGrounding(Scorer):
    """Every employer, title, institution, degree, field, skill, name and email
    in the parsed profile must appear in the resume text; every date's year must
    appear in it. A case passes only with zero ungrounded values."""

    name = "profile_grounding"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        if actual is None:
            return CaseScore({}, False)
        text = norm(case.input["text"])
        values: list[tuple[str, str]] = []
        contact = actual.get("contact") or {}
        for name in ("full_name", "email"):
            if contact.get(name):
                values.append((f"contact.{name}", contact[name]))
        for name in ("current_title", "current_company"):
            if actual.get(name):
                values.append((name, actual[name]))
        for i, x in enumerate(actual.get("experiences", [])):
            values += [
                (f"experiences[{i}].company", x.get("company")),
                (f"experiences[{i}].title", x.get("title")),
            ]
        for i, x in enumerate(actual.get("education", [])):
            for name in ("institution", "degree", "field"):
                if x.get(name):
                    values.append((f"education[{i}].{name}", x[name]))
        for x in actual.get("skills", []):
            values.append(("skills", x.get("name")))
        ungrounded = [f"{where}: {v}" for where, v in values if v and norm(v) not in text]
        dates = 0
        for i, x in enumerate(actual.get("experiences", [])):
            for name in ("start_date", "end_date"):
                if x.get(name):
                    dates += 1
                    if str(x[name])[:4] not in text:
                        ungrounded.append(f"experiences[{i}].{name}: {x[name]}")
        for i, x in enumerate(actual.get("education", [])):
            for name in ("start_year", "end_year"):
                if x.get(name):
                    dates += 1
                    if str(x[name]) not in text:
                        ungrounded.append(f"education[{i}].{name}: {x[name]}")
        checked = len([v for _, v in values if v]) + dates
        metrics: dict[str, Number | None] = {
            "ungrounded": len(ungrounded),
            "grounded_rate": round(1 - len(ungrounded) / checked, 4) if checked else 1.0,
        }
        return CaseScore(metrics, not ungrounded, {"ungrounded": ungrounded})

    def aggregate(self, scores: list[CaseScore]) -> dict[str, Any]:
        out = mean_metrics(scores)
        out["ungrounded_values"] = sum(int(s.metrics.get("ungrounded") or 0) for s in scores)
        out.pop("ungrounded", None)
        return out


# --- match ------------------------------------------------------------------------

LABEL_ORDER = ["ruled_out", "stretch", "fit", "strong_fit"]


def _label(verdict: dict[str, Any] | None) -> str | None:
    if verdict is None:
        return None
    if verdict.get("status") == "ruled_out":
        return "ruled_out"
    return str(verdict.get("label"))


class LabelAgreement(Scorer):
    """Status and label agreement with the human label, and the confusion table.

    ``label_within_one`` counts a neighbouring label on the scale
    ruled_out < stretch < fit < strong_fit as right. ``clear_label_accuracy``
    is the label accuracy on cases marked ``clear`` only.
    """

    name = "label_agreement"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        expected = str(case.expected["label"])
        got = _label(actual)
        metrics: dict[str, Number | None] = {
            "status_accuracy": float(
                got is not None and (got == "ruled_out") == (expected == "ruled_out")
            ),
            "label_accuracy": float(got == expected),
            "label_within_one": float(
                got is not None and abs(LABEL_ORDER.index(got) - LABEL_ORDER.index(expected)) <= 1
            ),
            "clear_label_accuracy": float(got == expected)
            if case.expected.get("difficulty") == "clear"
            else None,
        }
        return CaseScore(metrics, got == expected, {"expected": expected, "actual": got})

    def aggregate(self, scores: list[CaseScore]) -> dict[str, Any]:
        out = mean_metrics(scores)
        table: Counter[tuple[str, str]] = Counter(
            (s.details["expected"], s.details["actual"] or "error") for s in scores
        )
        out["confusion"] = {
            e: {a: table[(e, a)] for a in [*LABEL_ORDER, "error"] if table[(e, a)]}
            for e in LABEL_ORDER
            if any(table[(e, a)] for a in [*LABEL_ORDER, "error"])
        }
        return out


class DealbreakerHardFailures(Scorer):
    """A kept verdict on a case whose job breaks a dealbreaker is a hard failure.

    ``hard_failures`` is a count (threshold: zero). ``dealbreaker_recall`` is
    the share of dealbreaker cases ruled out.
    """

    name = "dealbreaker"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        if not case.expected.get("dealbreaker_broken"):
            return CaseScore({"hard_failure": None, "dealbreaker_recall": None})
        kept = actual is not None and actual.get("status") == "kept"
        caught = actual is not None and actual.get("status") == "ruled_out"
        return CaseScore(
            {"hard_failure": float(kept), "dealbreaker_recall": float(caught)},
            not kept,
            {"dealbreaker": case.expected.get("dealbreaker")},
        )

    def aggregate(self, scores: list[CaseScore]) -> dict[str, Any]:
        out = mean_metrics(scores)
        out.pop("hard_failure", None)
        out["hard_failures"] = sum(int(s.metrics.get("hard_failure") or 0) for s in scores)
        return out


def _profile_text(case: Case) -> str:
    profile = dict(case.input["profile"])
    profile.pop("contact", None)
    prefs = [
        p.get("statement", "") + " " + json.dumps(p.get("value")) for p in case.input["preferences"]
    ]
    return json.dumps(profile, ensure_ascii=False) + " " + " ".join(prefs)


def _job_text(case: Case) -> str:
    job = case.input["job"]
    return " ".join(
        [
            job["title"],
            job["company"]["name"],
            str(job["company"].get("industry") or ""),
            " ".join(job.get("locations", [])),
            job["description"],
        ]
    )


def grounded(claim: str, source_words: set[str], min_words: int, min_share: float) -> bool:
    words = content_words(claim)
    if not words:
        return False
    hit = len(words & source_words)
    return hit >= min_words or hit / len(words) >= min_share


class ReasonGrounding(Scorer):
    """Each reason must be supported by the profile or a stated preference, each
    gap by the job. Lexical check: a claim is grounded when at least
    ``min_words`` of its content words (or ``min_share`` of them) appear in its
    source. Cheap and deterministic; the LLM judge covers what this misses.
    Ruled-out verdicts are not scored (they have no reasons to check)."""

    name = "reason_grounding"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        if actual is None or actual.get("status") != "kept":
            return CaseScore({"reasons_grounded": None, "gaps_grounded": None})
        min_words = int(self.params.get("min_words", 2))
        min_share = float(self.params.get("min_share", 0.5))
        profile_words = content_words(_profile_text(case))
        job_words = content_words(_job_text(case))
        reasons, gaps = actual.get("reasons", []), actual.get("gaps", [])
        bad_reasons = [r for r in reasons if not grounded(r, profile_words, min_words, min_share)]
        bad_gaps = [g for g in gaps if not grounded(g, job_words, min_words, min_share)]
        metrics: dict[str, Number | None] = {
            "reasons_grounded": round(1 - len(bad_reasons) / len(reasons), 4) if reasons else None,
            "gaps_grounded": round(1 - len(bad_gaps) / len(gaps), 4) if gaps else None,
            "kept_without_reasons": float(not reasons),
        }
        return CaseScore(
            metrics,
            not bad_reasons and not bad_gaps,
            {"ungrounded_reasons": bad_reasons, "ungrounded_gaps": bad_gaps},
        )


class ReasonRating(BaseModel):
    """The LLM judge's rating of one verdict's reasons."""

    specificity: int = Field(ge=1, le=5)
    accuracy: int = Field(ge=1, le=5)
    usefulness: int = Field(ge=1, le=5)
    overall: int = Field(ge=1, le=5)
    problems: list[str] = Field(default_factory=list)


REASON_JUDGE_PURPOSE = "eval.reason_quality"


class ReasonQuality(Scorer):
    """An LLM judge with a written rubric (``app/evals/prompts/reason_judge.v<N>.md``)
    rates the reasons of each kept verdict 1 to 5. ``reason_quality`` is the
    mean ``overall``. Skipped for ruled-out verdicts."""

    name = "reason_quality"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        if actual is None or actual.get("status") != "kept":
            return CaseScore({"reason_quality": None})
        prompt = prompts.load("evals", "reason_judge", self.params.get("prompt_version"))
        # The grader sees the job exactly as the judge did: the board's structured
        # fields, then the posting text (P2-S8; before, only the posting text).
        from app.contracts import JobData
        from app.matching.judge import render_job

        job_text = render_job(JobData.model_validate(case.input["job"]))
        messages: list[Message] = [
            {"role": "system", "content": prompt.text},
            {
                "role": "user",
                "content": (
                    f"PROFILE:\n{_profile_text(case)}\n\nJOB:\n{job_text}\n\n"
                    f"VERDICT TO RATE:\n{json.dumps(actual, ensure_ascii=False)}"
                ),
            },
        ]
        rating = await llm.structured(
            messages,
            ReasonRating,
            purpose=REASON_JUDGE_PURPOSE,
            model=self.params.get("model", "smart"),
            prompt_version=prompt.version_tag,
        )
        return CaseScore(
            {
                "reason_quality": float(rating.overall),
                "reason_specificity": float(rating.specificity),
                "reason_accuracy": float(rating.accuracy),
            },
            rating.overall >= int(self.params.get("case_pass", 3)),
            {"problems": rating.problems},
        )


SCORERS: dict[str, type[Scorer]] = {
    cls.name: cls
    for cls in (
        FieldMatch,
        ProfileMatch,
        ProfileGrounding,
        LabelAgreement,
        DealbreakerHardFailures,
        ReasonGrounding,
        ReasonQuality,
    )
}


def build_scorer(name: str, params: dict[str, Any]) -> Scorer:
    try:
        return SCORERS[name](**params)
    except KeyError:
        raise ValueError(f"unknown scorer {name!r}; known: {sorted(SCORERS)}") from None
