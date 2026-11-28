"""Shared fixtures data for the tailoring tests."""

from __future__ import annotations

import json
from pathlib import Path

from app.contracts import JobData, ProfileData
from app.delivery.tailoring.schemas import RawDraft, RawEdit

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
JOBS = json.loads((FIXTURES / "jobs" / "jobs.json").read_text())


def asha() -> ProfileData:
    return ProfileData.model_validate_json(
        (FIXTURES / "resumes" / "asha-rao.profile.json").read_text()
    )


def job(index: int = 80) -> JobData:
    return JobData.model_validate(JOBS[index])


HONEST_SUMMARY = RawEdit(
    section="summary",
    before="Comfortable owning a system from design to on-call.",
    after="Comfortable owning a Go or Python system from design through on-call.",
    reason="The job wants engineers who own services end to end.",
)
HONEST_BULLET = RawEdit(
    section="experience",
    experience_index=0,
    bullet_index=1,
    before="Designed an idempotent payment routing service handling 1,800 transactions per second at peak.",
    after="Designed and ran an idempotent payment routing service in production, handling 1,800 transactions per second at peak.",
    reason="Shows production scale, which the job asks for.",
)
HONEST_SKILLS = RawEdit(
    section="skills",
    before="Python, Go, PostgreSQL, Kafka, Redis, AWS, Kubernetes, gRPC, Terraform, Distributed systems, REST APIs, Docker",
    after="Go, Kubernetes, Distributed systems, Python, PostgreSQL, Kafka, Redis, AWS, gRPC, Terraform, REST APIs, Docker",
    reason="Go and Kubernetes are named in the job.",
)
INVENTED_EMPLOYER = RawEdit(
    section="experience",
    experience_index=0,
    bullet_index=0,
    before="Led the rebuild of the merchant settlement ledger in Go, cutting reconciliation breaks by 70 percent.",
    after="Led the rebuild of the merchant settlement ledger in Go for Stripe, cutting reconciliation breaks by 70 percent.",
    reason="Names a well-known client.",
)
INVENTED_NUMBER = RawEdit(
    section="experience",
    experience_index=0,
    bullet_index=2,
    before="Mentored four engineers and ran the quarterly on-call and incident review process.",
    after="Mentored 12 engineers and ran the quarterly on-call and incident review process.",
    reason="Shows leadership.",
)
INVENTED_SKILL = RawEdit(
    section="experience",
    experience_index=1,
    bullet_index=0,
    before="Built the loan origination API in Python and PostgreSQL used by three partner banks.",
    after="Built the loan origination API in Python, PostgreSQL and TypeScript used by three partner banks.",
    reason="The job asks for TypeScript.",
)


def honest_draft() -> RawDraft:
    return RawDraft(edits=[HONEST_SUMMARY, HONEST_BULLET, HONEST_SKILLS])


def mixed_draft() -> RawDraft:
    return RawDraft(
        edits=[HONEST_SUMMARY, INVENTED_EMPLOYER, INVENTED_NUMBER, INVENTED_SKILL, HONEST_BULLET]
    )
