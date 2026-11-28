"""The draft: one ``smart``-tier structured call, then the grounding check.

``smart`` because the job is judgment on wording under hard truthfulness
rules: picking what to emphasise for a job without overstating it. The
``fast`` tier parses resumes well (P1-S3) but parsing has a right answer to
copy; this has to resist the pull to write what the job wants to read.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app import llm
from app.contracts import JobData, ProfileData
from app.delivery.tailoring.grounding import ground_edits
from app.delivery.tailoring.schemas import DroppedEdit, RawDraft, TailoredEdit
from app.llm import Message, ModelTier, prompts

PURPOSE = "delivery.tailor_resume"
PROMPT_ROOT = Path(__file__).resolve().parents[1]  # prompts.load("tailoring", ...) -> ./prompts
PROMPT_NAME = "draft"
MAX_JOB_CHARS = 8000
MAX_RESUME_CHARS = 12000


@dataclass
class DraftResult:
    edits: list[TailoredEdit]
    dropped: list[DroppedEdit] = field(default_factory=list)
    prompt_version: str = ""


def load_prompt() -> prompts.Prompt:
    return prompts.load("tailoring", PROMPT_NAME, root=PROMPT_ROOT)


def render_profile(profile: ProfileData) -> str:
    """The profile as the model sees it, with jobs and bullets numbered."""
    lines = [f"SUMMARY:\n{profile.summary or '(none)'}", "", "EXPERIENCE:"]
    for i, exp in enumerate(profile.experiences):
        start = exp.start_date.strftime("%b %Y") if exp.start_date else "?"
        end = (
            "Present"
            if exp.is_current
            else (exp.end_date.strftime("%b %Y") if exp.end_date else "?")
        )
        lines.append(f"[{i}] {exp.title}, {exp.company} ({start} - {end})")
        for j, bullet in enumerate(exp.bullets):
            lines.append(f"    [{i}.{j}] {bullet}")
    lines.append("")
    lines.append("SKILLS: " + ", ".join(s.name for s in profile.skills))
    if profile.education:
        lines.append("")
        lines.append("EDUCATION:")
        for edu in profile.education:
            lines.append("  " + ", ".join(v for v in (edu.degree, edu.field, edu.institution) if v))
    return "\n".join(lines)


def render_job(job: JobData) -> str:
    head = f"{job.title} at {job.company.name}"
    if job.locations:
        head += f" ({', '.join(job.locations)})"
    skills = f"\nSkills asked for: {', '.join(job.skills)}" if job.skills else ""
    return f"{head}{skills}\n\n{job.description[:MAX_JOB_CHARS]}"


def build_messages(
    profile: ProfileData,
    resume_text: str,
    job: JobData,
    reasons: list[str],
    gaps: list[str],
    prompt: prompts.Prompt,
) -> list[Message]:
    match = ""
    if reasons or gaps:
        match = (
            "\n\nMATCH REASONS (why it fits):\n"
            + "\n".join(f"- {r}" for r in reasons)
            + "\n\nMATCH GAPS (the person lacks these; never claim them):\n"
            + "\n".join(f"- {g}" for g in gaps or ["(none listed)"])
        )
    user = (
        f"PROFILE:\n{render_profile(profile)}\n\n"
        f"RESUME TEXT:\n{resume_text[:MAX_RESUME_CHARS]}\n\n"
        f"JOB:\n{render_job(job)}{match}"
    )
    return [{"role": "system", "content": prompt.text}, {"role": "user", "content": user}]


async def draft_edits(
    profile: ProfileData,
    resume_text: str,
    job: JobData,
    reasons: list[str] | None = None,
    gaps: list[str] | None = None,
    *,
    model: ModelTier | str = ModelTier.SMART,
) -> DraftResult:
    """Proposed edits for ``job``, grounded. Raises ``LlmError`` on provider failure."""
    prompt = load_prompt()
    reasons, gaps = list(reasons or []), list(gaps or [])
    raw = await llm.structured(
        build_messages(profile, resume_text, job, reasons, gaps, prompt),
        RawDraft,
        purpose=PURPOSE,
        model=model,
        prompt_version=prompt.version_tag,
    )
    kept, dropped = ground_edits(
        raw.edits, profile=profile, resume_text=resume_text, job=job, gaps=gaps
    )
    return DraftResult(kept, dropped, prompt.version_tag)
