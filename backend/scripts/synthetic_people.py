"""Synthetic candidates for trying the hiring side: made-up people, real embeddings.

    uv run python -m scripts.synthetic_people build   # add them (safe to run again)
    uv run python -m scripts.synthetic_people reset   # remove them, and only them

Every person has an email at ``synthetic.example.com`` (a reserved domain, so
no mail can reach it and nobody can sign in as them). A profile is written the
same way a saved profile is, then embedded with whichever model the
environment is set to, so company search and shortlists find them. Twelve
kinds of work, each at four levels, spread over nine countries: 48 people.
Nothing here is a real person.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date

from sqlalchemy import delete, select

from app import models as _all_models  # noqa: F401
from app.contracts import ProfileData
from app.core.auth_models import User
from app.core.db import dispose_engine, session_scope
from app.people import profiles

DOMAIN = "synthetic.example.com"

# (seniority, years, title prefix, the scope they work at)
LEVELS = [
    ("mid", 4, "", "owns features end to end"),
    ("senior", 8, "Senior ", "leads projects across a team"),
    ("staff", 12, "Staff ", "sets direction across several teams"),
    ("director", 16, "Director, ", "runs the function and its managers"),
]

# (city, country code, work authorization)
PLACES = [
    ("Bengaluru, India", "IN", "Indian citizen"),
    ("San Francisco, United States", "US", "US citizen"),
    ("London, United Kingdom", "GB", "UK citizen"),
    ("Toronto, Canada", "CA", "Canadian citizen"),
    ("Berlin, Germany", "DE", "EU citizen"),
    ("Singapore", "SG", "Singapore permanent resident"),
    ("New York, United States", "US", "US permanent resident"),
    ("Pune, India", "IN", "Indian citizen"),
    ("Sydney, Australia", "AU", "Australian citizen"),
    ("Dubai, United Arab Emirates", "AE", "UAE resident"),
    ("Austin, United States", "US", "US citizen"),
    ("Hyderabad, India", "IN", "Indian citizen"),
]

NAMES = [
    "Aarav Mehta", "Maya Thompson", "Oliver Hughes", "Sofia Tremblay", "Jonas Keller",
    "Mei Ling Tan", "Daniel Rivera", "Ananya Joshi", "Chloe Nguyen", "Omar Farouk",
    "Grace Mitchell", "Rohan Varma", "Isha Kapoor", "Ethan Brooks", "Amelia Clarke",
    "Liam Fraser", "Hannah Schulz", "Wei Jie Lim", "Priya Raman", "Nikhil Deshmukh",
    "Zoe Anderson", "Yusuf Rahman", "Lucas Bennett", "Tanvi Iyer", "Neha Bansal",
    "Jacob Turner", "Emily Watson", "Noah Leblanc", "Lena Hoffmann", "Arjun Pillai",
    "Sarah Kim", "Kunal Shetty", "Ruby Edwards", "Hassan Ali", "Megan Foster",
    "Siddharth Rao", "Divya Menon", "Ryan Cooper", "Charlotte Evans", "Mathieu Roy",
    "Felix Braun", "Aisha Noor", "Olivia Martinez", "Varun Kulkarni", "Jack Wilson",
    "Farah Siddiqui", "Natalie Reed", "Karthik Subramanian",
]  # fmt: skip

# What each kind of work looks like: title, one-line focus, industry, the employers,
# the skills, and three things they did (with a number, the way a resume says it).
KINDS: list[dict[str, object]] = [
    {
        "title": "Backend Engineer",
        "focus": "payments and customer-facing APIs",
        "employers": ["Ledgerline", "Paycrest"],
        "skills": ["Python", "API design", "PostgreSQL", "Kafka", "AWS", "Distributed systems"],
        "did": [
            "Built the customer-facing payments API in Python, serving 4,000 requests a second.",
            "Cut p99 latency of the checkout API from 900 ms to 180 ms by redesigning the "
            "PostgreSQL schema and adding a cache.",
            "Ran the on-call rotation and incident reviews for the payments platform.",
        ],
    },
    {
        "title": "Frontend Engineer",
        "focus": "design systems and fast web apps",
        "employers": ["Brightdesk", "Formwise"],
        "skills": ["TypeScript", "React", "Next.js", "CSS", "Accessibility", "Web performance"],
        "did": [
            "Built the component library in React and TypeScript used by 9 product teams.",
            "Brought the dashboard's largest contentful paint from 4.1 s to 1.3 s.",
            "Made the checkout flow pass WCAG 2.2 AA, with keyboard and screen reader support.",
        ],
    },
    {
        "title": "Machine Learning Engineer",
        "focus": "ranking and recommendation models in production",
        "employers": ["Signalworks", "Northbeam Labs"],
        "skills": ["Python", "PyTorch", "Recommender systems", "MLOps", "SQL", "Feature stores"],
        "did": [
            "Trained and shipped the ranking model behind search, lifting click-through "
            "by 11 percent.",
            "Built the feature store and training pipeline serving 40 models.",
            "Cut model serving cost by 35 percent by batching and quantising inference.",
        ],
    },
    {
        "title": "Data Engineer",
        "focus": "warehouses and streaming pipelines",
        "employers": ["Tidewater Data", "Gridline"],
        "skills": ["SQL", "Spark", "Airflow", "dbt", "Snowflake", "Data modelling"],
        "did": [
            "Built the streaming pipeline that lands 2 billion events a day in the warehouse.",
            "Moved 300 Airflow jobs to dbt models with tests, halving failed runs.",
            "Designed the customer data model used by finance and product analytics.",
        ],
    },
    {
        "title": "Platform Engineer",
        "focus": "Kubernetes, deploys and reliability",
        "employers": ["Hexacloud", "Railhead"],
        "skills": ["Kubernetes", "Terraform", "Go", "CI/CD", "Observability", "AWS"],
        "did": [
            "Ran the Kubernetes platform for 120 services across three regions.",
            "Cut deploy time from 40 minutes to 6 with a new CI/CD pipeline.",
            "Set service level objectives and alerting that halved pages out of hours.",
        ],
    },
    {
        "title": "Mobile Engineer",
        "focus": "consumer apps on iOS and Android",
        "employers": ["Pocketwise", "Lumo Health"],
        "skills": ["Swift", "Kotlin", "React Native", "Mobile performance", "App Store release"],
        "did": [
            "Built the iOS and Android apps used by 3 million people a month.",
            "Brought the crash-free rate from 97.8 to 99.7 percent.",
            "Shipped offline mode, which lifted weekly retention by 6 percent.",
        ],
    },
    {
        "title": "Product Designer",
        "focus": "complex B2B and healthcare tools",
        "employers": ["Clinica", "Workbench"],
        "skills": ["Figma", "User research", "Design systems", "Prototyping", "Interaction design"],
        "did": [
            "Led design for the clinician dashboard used in 200 hospitals.",
            "Ran research with 60 customers that reshaped the onboarding flow and lifted "
            "completion by 24 percent.",
            "Built the design system in Figma with engineering, adopted by 5 teams.",
        ],
    },
    {
        "title": "Product Manager",
        "focus": "B2B workflow and automation products",
        "employers": ["Flowstack", "Opsly"],
        "skills": ["Product strategy", "Roadmapping", "SQL", "Experimentation", "Pricing"],
        "did": [
            "Owned the automation product from zero to 14 million dollars a year.",
            "Ran 30 experiments on activation, lifting it from 31 to 46 percent.",
            "Repriced the plans with sales and finance, raising revenue per account 18 percent.",
        ],
    },
    {
        "title": "Data Scientist",
        "focus": "experimentation and forecasting",
        "employers": ["Meridian Analytics", "Cartwheel"],
        "skills": ["Python", "Statistics", "Causal inference", "SQL", "Forecasting"],
        "did": [
            "Built the demand forecast used to plan inventory across 400 stores.",
            "Designed the experimentation platform's statistics, used for 500 tests a year.",
            "Found the churn drivers that led to a retention programme saving 9 percent of "
            "accounts.",
        ],
    },
    {
        "title": "Account Executive",
        "focus": "selling developer tools to enterprises",
        "employers": ["Stackforge", "Queryhouse"],
        "skills": ["Enterprise sales", "Negotiation", "Salesforce", "Developer tools", "MEDDIC"],
        "did": [
            "Closed 4.2 million dollars in new business in a year, 140 percent of quota.",
            "Opened the financial services segment, landing 6 named accounts.",
            "Ran proofs of concept with engineering teams of up to 2,000 developers.",
        ],
    },
    {
        "title": "Growth Marketer",
        "focus": "paid and lifecycle growth for consumer apps",
        "employers": ["Kite Money", "Looproom"],
        "skills": ["Paid acquisition", "Lifecycle marketing", "SEO", "Analytics", "Copywriting"],
        "did": [
            "Ran paid acquisition with a 6 million dollar budget, cutting cost per customer "
            "28 percent.",
            "Built the lifecycle email and push programme that lifted 30-day retention 9 percent.",
            "Grew organic search traffic from 80,000 to 450,000 visits a month.",
        ],
    },
    {
        "title": "Security Engineer",
        "focus": "application and cloud security",
        "employers": ["Vaultline", "Harbor Shield"],
        "skills": ["Application security", "Cloud security", "Threat modelling", "Python", "SOC 2"],
        "did": [
            "Ran the application security programme for 300 engineers.",
            "Led the SOC 2 Type II and ISO 27001 audits with no major findings.",
            "Built automated secret and dependency scanning into every pipeline.",
        ],
    },
]


def email_for(n: int) -> str:
    return f"person{n:02d}@{DOMAIN}"


def people() -> list[tuple[str, ProfileData]]:
    out: list[tuple[str, ProfileData]] = []
    n = 0
    for k, kind in enumerate(KINDS):
        for lv, (seniority, years, prefix, scope) in enumerate(LEVELS):
            city, country, auth = PLACES[(k + lv * 5) % len(PLACES)]
            title = f"{prefix}{kind['title']}"
            if seniority == "director":
                title = f"Director of {str(kind['title']).replace(' Engineer', ' Engineering')}"
            employers: list[str] = kind["employers"]  # type: ignore[assignment]
            did: list[str] = kind["did"]  # type: ignore[assignment]
            skills: list[str] = kind["skills"]  # type: ignore[assignment]
            first_year = 2026 - years
            split = 2026 - max(2, years // 2)
            data = ProfileData.model_validate(
                {
                    "contact": {"full_name": NAMES[n % len(NAMES)], "email": email_for(n)},
                    "headline": f"{title}, {kind['focus']}",
                    "summary": (
                        f"{years} years in {kind['focus']}. {title} who {scope}. "
                        f"Works mostly with {', '.join(skills[:3])}."
                    ),
                    "years_experience": years,
                    "seniority": seniority,
                    "current_title": title,
                    "current_company": employers[0],
                    "location": city,
                    "country": country,
                    "work_authorization": auth,
                    "experiences": [
                        {
                            "company": employers[0],
                            "title": title,
                            "location": city,
                            "start_date": date(split, 3, 1).isoformat(),
                            "is_current": True,
                            "bullets": [*did[:2], f"As {title.lower()}, {scope}."],
                        },
                        {
                            "company": employers[1],
                            "title": str(kind["title"]),
                            "location": city,
                            "start_date": date(first_year, 7, 1).isoformat(),
                            "end_date": date(split, 2, 1).isoformat(),
                            "bullets": did[2:],
                        },
                    ],
                    "education": [
                        {"institution": "State University", "degree": "BSc", "field": "Computing"}
                    ],
                    "skills": [
                        {"name": s, "years": min(years, 3 + i)} for i, s in enumerate(skills)
                    ],
                }
            )
            out.append((email_for(n), data))
            n += 1
    return out


async def build() -> int:
    made = 0
    for email, data in people():
        async with session_scope() as session:
            user = await session.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(email=email, name=data.contact.full_name, role="candidate")
                session.add(user)
                await session.flush()
            row = await profiles.get_or_create_for_user(session, user.id)
            await profiles.write_data(session, row, data)
            row.visibility = "visible"
            made += await profiles.embed_profile(session, row)
    return made


async def reset() -> int:
    async with session_scope() as session:
        result = await session.execute(delete(User).where(User.email.like(f"%@{DOMAIN}")))
        return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def _main(command: str) -> int:
    try:
        if command == "build":
            made = await build()
            print(f"{len(people())} synthetic people are in place; {made} embedded just now.")
        else:
            print(f"Removed {await reset()} synthetic people.")
    finally:
        await dispose_engine()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts.synthetic_people", description=__doc__)
    parser.add_argument("command", choices=["build", "reset"])
    return asyncio.run(_main(parser.parse_args(argv).command))


if __name__ == "__main__":
    sys.exit(main())
