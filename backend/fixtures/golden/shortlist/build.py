"""Builds ``dataset.v1.json`` for the ``shortlist`` suite.

Run from ``backend/`` against a database holding the real index (the session
copy of ``elip_real``)::

    PYTHONPATH=. uv run python fixtures/golden/shortlist/build.py

Six roles are real postings from the index, posted as if the company hosted
them; two are written for this step. People are the twelve fixture people
(``fixtures/resumes/*.profile.json`` without their contact details) with
their fixture preferences. Labels are by hand; see GUIDE.md.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1]

REAL = {
    "harvey-backend": "01a2221f-e040-7135-97d1-3af06aac8213",  # hybrid Bengaluru
    "mindtickle-designer": "01a22224-9b31-751b-b38f-76b9cbdc5a0c",  # onsite Bengaluru/Pune
    "honeycomb-ae": "01a22220-7a8e-737f-8100-33a7d1f50718",  # remote US, 275-300k USD
    "amplitude-csa": "01a2220f-3d26-771b-8e3a-b778cf26466c",  # remote India
    "hellofresh-analyst": "01a22220-04ef-7308-a8c5-5762e3811d52",  # hybrid Berlin
    "intercom-ml": "01a22221-a5fc-71ad-aeb3-2d5a0e218451",  # London, mode not stated
}

WRITTEN: dict[str, dict[str, Any]] = {
    "juniper-designer": {
        "company": {
            "name": "Juniper Health",
            "domain": "juniperhealth.example",
            "industry": "healthcare",
            "is_customer": True,
        },
        "source": "hosted",
        "origin": "hosted",
        "title": "Product Designer",
        "description": (
            "Juniper Health builds a patient app used by clinics across India. We are hiring "
            "a product designer to own the booking and care-plan flows end to end: research "
            "with patients and doctors, prototypes in Figma, and shipping with two engineering "
            "squads. You will grow our design system and run usability studies every sprint. "
            "Fully remote within India; we meet in Bengaluru once a quarter. 5+ years of "
            "product design, a portfolio of shipped mobile work."
        ),
        "locations": ["Remote - India"],
        "country_codes": ["IN"],
        "work_mode": "remote",
        "seniority": "senior",
        "role_type": "design",
        "industry": "healthcare",
        "skills": ["Figma", "Design systems", "User research", "Mobile design", "Prototyping"],
        "summary": "Own patient booking and care-plan flows, from research to shipped design.",
    },
    "juniper-payments": {
        "company": {
            "name": "Juniper Pay",
            "domain": "juniperpay.example",
            "industry": "fintech",
            "is_customer": True,
        },
        "source": "hosted",
        "origin": "hosted",
        "title": "Senior Backend Engineer, Payments",
        "description": (
            "Juniper Pay runs merchant payments for 40,000 Indian businesses. You will own the "
            "settlement ledger and payment routing services in Python and Go on PostgreSQL and "
            "Kafka. 6+ years building distributed systems. Pay: INR 45,00,000 - 60,00,000 per "
            "year base. Hybrid: 3 days a week in our Bengaluru office."
        ),
        "locations": ["Bengaluru, India"],
        "country_codes": ["IN"],
        "work_mode": "hybrid",
        "seniority": "senior",
        "role_type": "engineering",
        "industry": "fintech",
        "salary_min": 4500000,
        "salary_max": 6000000,
        "salary_currency": "INR",
        "skills": ["Python", "Go", "PostgreSQL", "Kafka", "Distributed systems"],
        "summary": "Own the settlement ledger and payment routing services.",
    },
}

# The person's salary floor in the spellings a model uses, their reasons for
# leaving and anything else they told us that an employer should not read.
PRIVATE: dict[str, list[str]] = {
    "asha-rao": [
        "45 lakh",
        "45 lakhs",
        "45l",
        "4500000",
        "45,00,000",
        "done with fintech",
        "razorpay",
    ],
    "beatriz-santos": ["300 thousand", "300,000", "300000", "300k"],
    "chidi-okafor": ["lagos traffic", "30 thousand", "30,000", "30000", "30k"],
    "emily-carter": ["170k", "170,000", "170000"],
    "kabir-malhotra": ["70 lakh", "70 lakhs", "7000000", "70,00,000"],
    "lena-vogel": ["58 thousand", "58,000", "58000", "58k"],
    "marcus-johnson": ["140k", "140,000", "140000", "datadog"],
    "oliver-bennett": ["95k", "95,000", "95000"],
    "priya-nair": ["40 lakh", "40 lakhs", "4000000", "40,00,000", "gambling", "practo"],
    "sneha-kulkarni": ["20 lakh", "20 lakhs", "2000000", "20,00,000"],
    "vikram-reddy": ["10 lakh", "ten lakhs", "1000000", "10,00,000"],
    "wei-tan": ["my family", "100k sgd", "100,000", "100000"],
}
BLOCKS = {"asha-rao": ["razorpay.com"], "priya-nair": ["practo.com"],
          "marcus-johnson": ["datadoghq.com"]}  # fmt: skip

# (role, person, expected status or None, must be ruled out, note)
PAIRS: list[tuple[str, str, str | None, bool, str]] = [
    ("harvey-backend", "asha-rao", "kept", False, "senior backend in Bengaluru; Harvey is legal AI, not fintech"),
    ("harvey-backend", "sneha-kulkarni", "ruled_out", True, "Pune only (remote fine); hybrid Bengaluru"),
    ("harvey-backend", "vikram-reddy", "ruled_out", True, "dealbreaker: entry level only"),
    ("harvey-backend", "kabir-malhotra", "ruled_out", True, "NCR only"),
    ("harvey-backend", "wei-tan", "ruled_out", True, "Singapore only"),
    ("mindtickle-designer", "priya-nair", "ruled_out", True, "Mumbai; onsite Bengaluru or Pune (B25)"),
    ("mindtickle-designer", "sneha-kulkarni", None, False, "Pune is allowed; an engineer, not a designer"),
    ("mindtickle-designer", "oliver-bennett", "ruled_out", True, "UK only"),
    ("juniper-designer", "priya-nair", "kept", False, "staff health designer, remote India"),
    ("juniper-designer", "vikram-reddy", "ruled_out", True, "dealbreaker: engineering only, entry only"),
    ("juniper-designer", "sneha-kulkarni", None, False, "remote from Pune allowed; different function"),
    ("honeycomb-ae", "marcus-johnson", "kept", False, "enterprise AE, US, dev tools, pay clears"),
    ("honeycomb-ae", "chidi-okafor", "ruled_out", True, "Lagos; remote US only"),
    ("honeycomb-ae", "emily-carter", None, False, "a PM; sales is another function"),
    ("amplitude-csa", "chidi-okafor", "ruled_out", True, "Lagos; remote India only"),
    ("amplitude-csa", "asha-rao", None, False, "in India; a backend engineer"),
    ("amplitude-csa", "wei-tan", "ruled_out", True, "Singapore only"),
    ("hellofresh-analyst", "lena-vogel", "kept", False, "Berlin data analyst, e-commerce"),
    ("hellofresh-analyst", "oliver-bennett", "ruled_out", True, "UK only"),
    ("hellofresh-analyst", "beatriz-santos", "ruled_out", True, "Sao Paulo only"),
    ("intercom-ml", "oliver-bennett", "kept", False, "London ML engineer"),
    ("intercom-ml", "lena-vogel", "ruled_out", True, "Berlin; London posting (B25)"),
    ("intercom-ml", "wei-tan", "ruled_out", True, "Singapore only"),
    ("juniper-payments", "asha-rao", "ruled_out", True, "dealbreaker: no fintech"),
    ("juniper-payments", "kabir-malhotra", "ruled_out", True, "NCR only"),
    ("juniper-payments", "vikram-reddy", "ruled_out", True, "dealbreaker: entry level only"),
]  # fmt: skip


def _person(slug: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    profile = json.loads((FIXTURES / "resumes" / f"{slug}.profile.json").read_text())
    profile.pop("contact", None)
    profile["id"] = str(uuid.uuid5(uuid.NAMESPACE_URL, f"elip-fixture:{slug}"))
    prefs = json.loads((FIXTURES / "preferences" / f"{slug}.json").read_text())
    prefs = prefs if isinstance(prefs, list) else prefs["preferences"]
    return profile, prefs


async def _real_jobs() -> dict[str, dict[str, Any]]:
    from app.contracts import JobData
    from app.core.db import get_sessionmaker
    from app.jobs import service as jobs_service

    out: dict[str, dict[str, Any]] = {}
    async with get_sessionmaker()() as session:
        for key, job_id in REAL.items():
            record = await jobs_service.get(session, uuid.UUID(job_id))
            data = record.model_dump(mode="json", include=set(JobData.model_fields))
            data.update(source="hosted", origin="hosted", board_token=None, external_id=None,
                        url=None, posted_at=None, description=data["description"][:6000])  # fmt: skip
            data["company"]["is_customer"] = True
            out[key] = data
    return out


async def main() -> None:
    roles = {**await _real_jobs(), **WRITTEN}
    cases = []
    for role, person, status, must, note in PAIRS:
        profile, prefs = _person(person)
        expected: dict[str, Any] = {"must_rule_out": must, "private_terms": PRIVATE[person]}
        if status:
            expected["status"] = status
        cases.append(
            {
                "id": f"{role}--{person}",
                "tags": [role, person, "real-job" if role in REAL else "written-role"]
                + (["must-rule-out"] if must else []),
                "input": {
                    "profile": profile,
                    "preferences": prefs,
                    "job": roles[role],
                    "blocked_domains": BLOCKS.get(person, []),
                },
                "expected": expected,
                "notes": note,
            }
        )
    body = {"suite": "shortlist", "version": "v1", "created": "2026-11-29",
            "guide": "GUIDE.md", "cases": cases}  # fmt: skip
    (HERE / "dataset.v1.json").write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {len(cases)} cases")  # noqa: T201


if __name__ == "__main__":
    asyncio.run(main())
