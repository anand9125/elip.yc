"""Snapshot real public job postings into ``fixtures/jobs/jobs.json``.

    uv run python -m scripts.snapshot_jobs [--cache DIR] [--count 300]

Fetches the public job-board APIs of Greenhouse, Lever and Ashby (the same
endpoints as ``/home/anand/Dev/matchwise/app/ingest/sources.py``), turns each
posting into a ``JobData``, and keeps a spread of about 300 across functions,
seniority levels, work modes and countries.

The structured fields (seniority, work mode, countries, role type, salary,
skills, summary) are filled here by rules, not by an LLM, so the snapshot can
be rebuilt without a key. They are good enough to build and test against;
P1-S2's cleanup step produces the real ones. This is a development tool: it
needs the network and is not part of the test suite.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.contracts import (
    CompanyData,
    CompanySize,
    EmploymentType,
    Industry,
    JobData,
    JobSourceKind,
    RoleType,
    Seniority,
    WorkMode,
)

OUT = Path(__file__).resolve().parents[1] / "fixtures" / "jobs" / "jobs.json"
USER_AGENT = "job-fixture-snapshot/0.1"

# (source, board token, name, domain, industry, size)
BOARDS: list[tuple[str, str, str, str, str, str]] = [
    ("greenhouse", "stripe", "Stripe", "stripe.com", "fintech", "5001+"),
    ("greenhouse", "anthropic", "Anthropic", "anthropic.com", "ai", "1001-5000"),
    ("greenhouse", "figma", "Figma", "figma.com", "productivity", "1001-5000"),
    ("greenhouse", "databricks", "Databricks", "databricks.com", "data_infrastructure", "5001+"),
    ("greenhouse", "cloudflare", "Cloudflare", "cloudflare.com", "security", "1001-5000"),
    ("greenhouse", "gitlab", "GitLab", "gitlab.com", "developer_tools", "1001-5000"),
    ("greenhouse", "mongodb", "MongoDB", "mongodb.com", "data_infrastructure", "5001+"),
    ("greenhouse", "datadog", "Datadog", "datadoghq.com", "developer_tools", "5001+"),
    ("greenhouse", "elastic", "Elastic", "elastic.co", "data_infrastructure", "1001-5000"),
    ("greenhouse", "okta", "Okta", "okta.com", "security", "5001+"),
    ("greenhouse", "waymo", "Waymo", "waymo.com", "automotive", "1001-5000"),
    ("greenhouse", "sumup", "SumUp", "sumup.com", "fintech", "1001-5000"),
    ("greenhouse", "canonical", "Canonical", "canonical.com", "developer_tools", "1001-5000"),
    ("greenhouse", "toast", "Toast", "toasttab.com", "saas", "5001+"),
    ("greenhouse", "brex", "Brex", "brex.com", "fintech", "1001-5000"),
    ("greenhouse", "celonis", "Celonis", "celonis.com", "saas", "1001-5000"),
    ("greenhouse", "adyen", "Adyen", "adyen.com", "fintech", "1001-5000"),
    ("greenhouse", "flexport", "Flexport", "flexport.com", "logistics", "1001-5000"),
    ("greenhouse", "airbnb", "Airbnb", "airbnb.com", "travel", "5001+"),
    ("greenhouse", "duolingo", "Duolingo", "duolingo.com", "education", "201-1000"),
    (
        "greenhouse",
        "razorpaysoftwareprivatelimited",
        "Razorpay",
        "razorpay.com",
        "fintech",
        "1001-5000",
    ),
    ("greenhouse", "groww", "Groww", "groww.in", "fintech", "1001-5000"),
    ("greenhouse", "monzo", "Monzo", "monzo.com", "fintech", "1001-5000"),
    ("greenhouse", "n26", "N26", "n26.com", "fintech", "1001-5000"),
    ("greenhouse", "quintoandar", "QuintoAndar", "quintoandar.com.br", "real_estate", "1001-5000"),
    ("greenhouse", "gympass", "Wellhub", "wellhub.com", "hr_tech", "1001-5000"),
    ("greenhouse", "moniepoint", "Moniepoint", "moniepoint.com", "fintech", "1001-5000"),
    ("greenhouse", "vtex", "VTEX", "vtex.com", "ecommerce", "1001-5000"),
    ("greenhouse", "druva", "Druva", "druva.com", "data_infrastructure", "1001-5000"),
    ("greenhouse", "coursera", "Coursera", "coursera.org", "education", "1001-5000"),
    ("greenhouse", "discord", "Discord", "discord.com", "social", "201-1000"),
    (
        "greenhouse",
        "wildlifestudios",
        "Wildlife Studios",
        "wildlifestudios.com",
        "gaming",
        "201-1000",
    ),
    ("greenhouse", "instacart", "Instacart", "instacart.com", "marketplace", "1001-5000"),
    ("greenhouse", "tide", "Tide", "tide.co", "fintech", "1001-5000"),
    ("greenhouse", "intercom", "Intercom", "intercom.com", "saas", "1001-5000"),
    ("greenhouse", "contentful", "Contentful", "contentful.com", "saas", "201-1000"),
    ("greenhouse", "scaleai", "Scale AI", "scale.com", "ai", "201-1000"),
    ("greenhouse", "reddit", "Reddit", "reddit.com", "social", "1001-5000"),
    ("ashby", "openai", "OpenAI", "openai.com", "ai", "1001-5000"),
    ("ashby", "linear", "Linear", "linear.app", "productivity", "51-200"),
    ("ashby", "ramp", "Ramp", "ramp.com", "fintech", "1001-5000"),
    ("ashby", "notion", "Notion", "notion.so", "productivity", "201-1000"),
    ("ashby", "replit", "Replit", "replit.com", "developer_tools", "51-200"),
    ("ashby", "supabase", "Supabase", "supabase.com", "developer_tools", "51-200"),
    ("ashby", "posthog", "PostHog", "posthog.com", "developer_tools", "51-200"),
    ("ashby", "harvey", "Harvey", "harvey.ai", "legal_tech", "201-1000"),
    ("ashby", "perplexity", "Perplexity", "perplexity.ai", "ai", "201-1000"),
    ("ashby", "elevenlabs", "ElevenLabs", "elevenlabs.io", "ai", "201-1000"),
    ("ashby", "n8n", "n8n", "n8n.io", "developer_tools", "51-200"),
    ("ashby", "lovable", "Lovable", "lovable.dev", "ai", "51-200"),
    ("ashby", "synthesia", "Synthesia", "synthesia.io", "ai", "201-1000"),
    ("ashby", "sentry", "Sentry", "sentry.io", "developer_tools", "201-1000"),
    ("ashby", "multiverse", "Multiverse", "multiverse.io", "education", "201-1000"),
    ("lever", "cred", "CRED", "cred.club", "fintech", "201-1000"),
    ("lever", "meesho", "Meesho", "meesho.com", "ecommerce", "1001-5000"),
    ("lever", "paytm", "Paytm", "paytm.com", "fintech", "5001+"),
    ("lever", "zeta", "Zeta", "zeta.tech", "fintech", "1001-5000"),
    ("lever", "mindtickle", "Mindtickle", "mindtickle.com", "saas", "201-1000"),
    ("lever", "spotify", "Spotify", "spotify.com", "media", "5001+"),
    ("lever", "palantir", "Palantir", "palantir.com", "saas", "1001-5000"),
    ("lever", "veeva", "Veeva Systems", "veeva.com", "healthcare", "5001+"),
    ("lever", "swile", "Swile", "swile.co", "hr_tech", "201-1000"),
]

# How many postings of each function to keep (sums to the target count).
QUOTAS: dict[RoleType, float] = {
    RoleType.ENGINEERING: 0.29, RoleType.DATA: 0.08, RoleType.DESIGN: 0.08,
    RoleType.PRODUCT: 0.08, RoleType.SALES: 0.12, RoleType.MARKETING: 0.09,
    RoleType.OPERATIONS: 0.09, RoleType.CUSTOMER_SUCCESS: 0.06, RoleType.FINANCE: 0.04,
    RoleType.PEOPLE: 0.03, RoleType.LEGAL: 0.02, RoleType.RESEARCH: 0.02,
}  # fmt: skip

# --- places -------------------------------------------------------------------

COUNTRIES: dict[str, str] = {
    "united states": "US", "usa": "US", "u.s.": "US", "us": "US", "united kingdom": "GB",
    "uk": "GB", "england": "GB", "scotland": "GB", "india": "IN", "germany": "DE",
    "france": "FR", "ireland": "IE", "netherlands": "NL", "the netherlands": "NL",
    "spain": "ES", "portugal": "PT", "italy": "IT", "poland": "PL", "sweden": "SE",
    "denmark": "DK", "norway": "NO", "finland": "FI", "switzerland": "CH", "austria": "AT",
    "belgium": "BE", "czech republic": "CZ", "czechia": "CZ", "romania": "RO", "bulgaria": "BG",
    "greece": "GR", "hungary": "HU", "serbia": "RS", "estonia": "EE", "lithuania": "LT",
    "turkey": "TR", "israel": "IL", "united arab emirates": "AE", "uae": "AE",
    "saudi arabia": "SA", "egypt": "EG", "nigeria": "NG", "kenya": "KE", "south africa": "ZA",
    "ghana": "GH", "canada": "CA", "mexico": "MX", "brazil": "BR", "brasil": "BR",
    "argentina": "AR", "colombia": "CO", "chile": "CL", "peru": "PE", "uruguay": "UY",
    "singapore": "SG", "japan": "JP", "south korea": "KR", "korea": "KR", "china": "CN",
    "hong kong": "HK", "taiwan": "TW", "australia": "AU", "new zealand": "NZ",
    "indonesia": "ID", "malaysia": "MY", "thailand": "TH", "vietnam": "VN", "philippines": "PH",
    "pakistan": "PK", "bangladesh": "BD", "sri lanka": "LK", "luxembourg": "LU",
}  # fmt: skip

CITIES: dict[str, str] = {
    "san francisco": "US", "new york": "US", "nyc": "US", "seattle": "US", "austin": "US",
    "boston": "US", "chicago": "US", "los angeles": "US", "denver": "US", "atlanta": "US",
    "mountain view": "US", "palo alto": "US", "sunnyvale": "US", "san jose": "US",
    "washington": "US", "miami": "US", "phoenix": "US", "pittsburgh": "US", "bellevue": "US",
    "raleigh": "US", "salt lake city": "US", "san diego": "US", "dallas": "US", "houston": "US",
    "philadelphia": "US", "portland": "US", "nashville": "US", "columbus": "US",
    "pleasanton": "US", "south san francisco": "US", "san mateo": "US", "foster city": "US",
    "london": "GB", "manchester": "GB", "edinburgh": "GB", "cardiff": "GB", "bristol": "GB",
    "cambridge": "GB", "bengaluru": "IN", "bangalore": "IN", "gurugram": "IN", "gurgaon": "IN",
    "mumbai": "IN", "pune": "IN", "hyderabad": "IN", "chennai": "IN", "noida": "IN",
    "new delhi": "IN", "delhi": "IN", "kolkata": "IN", "ahmedabad": "IN", "berlin": "DE",
    "munich": "DE", "hamburg": "DE", "cologne": "DE", "frankfurt": "DE", "paris": "FR",
    "dublin": "IE", "amsterdam": "NL", "madrid": "ES", "barcelona": "ES", "lisbon": "PT",
    "porto": "PT", "milan": "IT", "rome": "IT", "warsaw": "PL", "krakow": "PL",
    "stockholm": "SE", "copenhagen": "DK", "oslo": "NO", "helsinki": "FI", "zurich": "CH",
    "vienna": "AT", "brussels": "BE", "prague": "CZ", "bucharest": "RO", "sofia": "BG",
    "tel aviv": "IL", "dubai": "AE", "lagos": "NG", "nairobi": "KE", "cape town": "ZA",
    "johannesburg": "ZA", "toronto": "CA", "vancouver": "CA", "montreal": "CA",
    "mexico city": "MX", "sao paulo": "BR", "são paulo": "BR", "rio de janeiro": "BR",
    "buenos aires": "AR", "bogota": "CO", "bogotá": "CO", "santiago": "CL", "tokyo": "JP",
    "seoul": "KR", "shanghai": "CN", "beijing": "CN", "sydney": "AU", "melbourne": "AU",
    "jakarta": "ID", "kuala lumpur": "MY", "bangkok": "TH", "manila": "PH", "belgrade": "RS",
    "tallinn": "EE", "vilnius": "LT", "istanbul": "TR", "riyadh": "SA", "auckland": "NZ",
}  # fmt: skip

US_STATES = [
    "AL",
    "AK",
    "AZ",
    "AR",
    "CA",
    "CO",
    "CT",
    "DE",
    "FL",
    "GA",
    "HI",
    "ID",
    "IL",
    "IN",
    "IA",
    "KS",
    "KY",
    "LA",
    "ME",
    "MD",
    "MA",
    "MI",
    "MN",
    "MS",
    "MO",
    "MT",
    "NE",
    "NV",
    "NH",
    "NJ",
    "NM",
    "NY",
    "NC",
    "ND",
    "OH",
    "OK",
    "OR",
    "PA",
    "RI",
    "SC",
    "SD",
    "TN",
    "TX",
    "UT",
    "VT",
    "VA",
    "WA",
    "WV",
    "WI",
    "WY",
    "DC",
]
_STATE_RE = re.compile(r",\s*(" + "|".join(US_STATES) + r")\b")
_REGIONS = {
    "emea",
    "apac",
    "latam",
    "americas",
    "europe",
    "asia",
    "global",
    "worldwide",
    "anywhere",
}


def countries_of(locations: list[str]) -> list[str]:
    found: list[str] = []
    for location in locations:
        text = location.lower()
        for names in (COUNTRIES, CITIES):
            for name, code in names.items():
                if re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", text) and code not in found:
                    # "us" and "uk" as words are too common inside other words to trust alone.
                    found.append(code)
        if (
            _STATE_RE.search(location)
            and "IN" not in location.split(",")[-1].strip()
            and "US" not in found
        ):
            found.append("US")
    return found


# --- classification -----------------------------------------------------------

ROLE_RULES: list[tuple[RoleType, str]] = [
    (RoleType.SALES, r"\b(solutions engineer|solutions architect|solutions consultant|sales engineer|presales|pre-sales)"),
    (RoleType.CUSTOMER_SUCCESS, r"\b(support engineer|technical support|customer success|customer support|support specialist|customer experience|technical account manager|implementation|onboarding|customer service|support agent|customer solutions|renewals)"),
    (RoleType.RESEARCH, r"\b(research scientist|research engineer|researcher(?!.*\bux\b)|research lead|applied scientist|member of technical staff, research)"),
    (RoleType.DATA, r"\b(data scientist|data analyst|analytics|data engineer|business intelligence|\bbi\b|analyst, data|data science|machine learning scientist|quantitative|statistician|insights)"),
    (RoleType.DESIGN, r"\b(designer|design lead|ux researcher|user researcher|ux research|design manager|creative director|illustrator|design program|head of design|director of design)"),
    (RoleType.ENGINEERING, r"\b(engineer|engineering|developer|sre|devops|architect|software|firmware|\bqa\b|programmer|technical staff|security analyst|sysadmin|\bcto\b)"),
    (RoleType.PRODUCT, r"\b(product manager|product lead|product owner|head of product|director of product|product management|vp,? product|group product|product operations|technical program manager|\btpm\b)"),
    (RoleType.MARKETING, r"\b(marketing|marketer|growth|seo|content|communications|comms|brand|demand gen|events?|public relations|\bpr\b|social media|copywriter|community manager|developer advocate|developer relations|devrel)"),
    (RoleType.LEGAL, r"\b(counsel|legal|paralegal|attorney|lawyer|privacy|regulatory)"),
    (RoleType.FINANCE, r"\b(finance|financial|accountant|accounting|tax|treasury|fp&a|controller|payroll|audit|procurement|billing|accounts (payable|receivable))"),
    (RoleType.PEOPLE, r"\b(recruiter|recruiting|talent|people partner|people operations|human resources|\bhr\b|hrbp|learning (and|&) development|compensation|workplace)"),
    (RoleType.SALES, r"\b(account executive|sales|business development|\bsdr\b|\bbdr\b|account manager|account lead|partnerships?|partner manager|alliances|go-to-market|\bgtm\b|deal desk)"),
    (RoleType.OPERATIONS, r"\b(operations|program manager|project manager|chief of staff|supply chain|strategy|logistics|business analyst|operator|risk|fraud|kyc|aml|compliance|trust (and|&) safety|facilities|executive assistant|office manager|vendor)"),
]  # fmt: skip
_ROLE = [(role, re.compile(pattern, re.I)) for role, pattern in ROLE_RULES]


def role_type_of(title: str, department: str | None) -> RoleType:
    for role, pattern in _ROLE:
        if pattern.search(title):
            return role
    if department:
        for role, pattern in _ROLE:
            if pattern.search(department):
                return role
    return RoleType.OTHER


_IC_MANAGER = re.compile(
    r"\b(product|account|program|project|customer success|success|marketing|community|partner|"
    r"partnerships?|campaign|content|brand|category|office|case|relationship|portfolio|territory|"
    r"channel|events?|growth|social media|vendor|risk|compliance|renewals?|implementation|"
    r"delivery|engagement|operations|strategy) manager\b",
    re.I,
)


def seniority_of(title: str) -> Seniority:
    t = title.lower()
    if re.search(r"\b(intern|internship|working student|apprentice|co-op|trainee)\b", t):
        return Seniority.INTERN
    if re.search(r"\b(vp|vice president|chief|cto|cfo|coo|ceo|svp|evp|general manager)\b", t):
        return Seniority.EXECUTIVE
    if re.search(r"\b(director|head of|head,)\b", t):
        return Seniority.DIRECTOR
    if re.search(r"\b(staff|principal|distinguished|fellow|architect)\b", t) or re.search(
        r"\b(tech|team|technical) lead\b|\blead\b", t
    ):
        return Seniority.STAFF
    if re.search(r"\bmanager\b", t) and not _IC_MANAGER.search(t):
        return Seniority.MANAGER
    if re.search(r"\b(senior|sr\.?|iii|iv)\b", t):
        return Seniority.SENIOR
    if re.search(
        r"\b(junior|jr\.?|graduate|new grad|entry|early career|associate|university)\b", t
    ):
        return Seniority.ENTRY
    return Seniority.MID


def employment_type_of(title: str, raw: str | None) -> EmploymentType:
    text = f"{title} {raw or ''}".lower()
    if re.search(r"\b(intern|internship|working student|co-op)\b", text):
        return EmploymentType.INTERNSHIP
    if re.search(r"\b(contract|contractor|freelance|fixed[- ]term)\b", text):
        return EmploymentType.CONTRACT
    if re.search(r"\bpart[- ]?time\b", text):
        return EmploymentType.PART_TIME
    if re.search(r"\b(temporary|temp)\b", text):
        return EmploymentType.TEMPORARY
    return EmploymentType.FULL_TIME


def work_mode_of(
    raw: str | None, locations: list[str], title: str, description: str
) -> WorkMode | None:
    signal = (raw or "").lower().replace("-", "").replace("_", "")
    if "remote" in signal:
        return WorkMode.REMOTE
    if "hybrid" in signal:
        return WorkMode.HYBRID
    if "onsite" in signal or "office" in signal:
        return WorkMode.ONSITE
    where = " ".join(locations).lower() + " " + title.lower()
    if re.search(r"\bhybrid\b", where):
        return WorkMode.HYBRID
    if re.search(r"\b(remote|anywhere|distributed|work from home|home based|home-based)\b", where):
        return WorkMode.REMOTE
    if re.search(r"\b(on[- ]?site|in[- ]office)\b", where):
        return WorkMode.ONSITE
    body = description.lower()
    if re.search(r"\bhybrid\b", body) or re.search(
        r"\d\s*(days?|x)\s*(a|per)\s*week in (the|our) office", body
    ):
        return WorkMode.HYBRID
    if re.search(r"\b(fully remote|remote[- ]first|100% remote|work remotely from)\b", body):
        return WorkMode.REMOTE
    if re.search(r"\b(on[- ]?site|in[- ]office|in the office (5|five) days|in[- ]person)\b", body):
        return WorkMode.ONSITE
    return None


SKILLS = [
    "Python", "Java", "JavaScript", "TypeScript", "Golang", "Rust", "C++", "C#", "Ruby", "Scala",
    "Kotlin", "Swift", "PHP", "Elixir", "React", "React Native", "Next.js", "Vue", "Angular",
    "Node.js", "Django", "FastAPI", "Flask", "Spring Boot", "Rails", "GraphQL", "REST APIs", "gRPC",
    "SQL", "PostgreSQL", "MySQL", "MongoDB", "Redis", "Elasticsearch", "Kafka", "RabbitMQ",
    "Spark", "Airflow", "dbt", "Snowflake", "BigQuery", "Redshift", "Databricks", "Hadoop",
    "AWS", "GCP", "Azure", "Kubernetes", "Docker", "Terraform", "Linux", "CI/CD", "Jenkins",
    "Prometheus", "Grafana", "Microservices", "Distributed systems", "System design",
    "Machine learning", "Deep learning", "PyTorch", "TensorFlow", "LLMs", "NLP",
    "Computer vision", "Reinforcement learning", "MLOps", "Data modeling", "ETL",
    "iOS", "Android", "Flutter", "Figma", "Sketch", "Prototyping", "User research",
    "Design systems", "Interaction design", "Visual design", "Usability testing", "Wireframing",
    "Product strategy", "Roadmapping", "A/B testing", "Experimentation", "Product analytics",
    "Agile", "Scrum", "Jira", "Stakeholder management", "Project management", "Program management",
    "Salesforce", "HubSpot", "Outreach", "Gong", "Prospecting", "Cold calling", "Negotiation",
    "Pipeline management", "Account management", "Enterprise sales", "SaaS sales", "Forecasting",
    "SEO", "SEM", "Content marketing", "Email marketing", "Paid social", "Performance marketing",
    "Google Analytics", "Marketo", "Copywriting", "Brand strategy", "Product marketing",
    "Demand generation", "Social media", "Public relations", "Event marketing",
    "Excel", "Tableau", "Looker", "Power BI", "Financial modeling", "Budgeting", "FP&A",
    "Accounting", "GAAP", "IFRS", "Auditing", "Tax", "Payroll", "NetSuite", "SAP",
    "Customer onboarding", "Customer support", "Zendesk", "Intercom", "Churn reduction",
    "Renewals", "Recruiting", "Sourcing", "Employee relations", "Compensation",
    "Contract negotiation", "Compliance", "Risk management", "KYC", "AML", "Fraud",
    "Supply chain", "Logistics", "Process improvement", "Vendor management", "Six Sigma",
    "Security", "Penetration testing", "Incident response", "Cryptography", "Networking",
    "Statistics", "R", "Pandas", "NumPy", "Data visualization", "Technical writing",
]  # fmt: skip
_AMBIGUOUS = {
    "R": r"(?<![A-Za-z&])R(?=[,/)]| and | or |\s+programming)",
    "Outreach": r"\bOutreach\.io\b|\bOutreach\b(?= ,| and Gong|, Gong|/)",
}
_SKILL_RE = [
    (skill, re.compile(_AMBIGUOUS.get(skill) or rf"(?<![A-Za-z0-9]){re.escape(skill)}(?![A-Za-z0-9+#])",
                       0 if skill in _AMBIGUOUS else re.I))
    for skill in SKILLS
]  # fmt: skip
_GO = re.compile(r"(?<![A-Za-z])Go(?=[,/)]| and | or |lang)")


# Words that are a skill in one function and boilerplate everywhere else
# ("competitive compensation", "information security training").
ROLE_ONLY: dict[str, set[RoleType]] = {
    "Recruiting": {RoleType.PEOPLE}, "Sourcing": {RoleType.PEOPLE}, "Compensation": {RoleType.PEOPLE},
    "Employee relations": {RoleType.PEOPLE},
    "Accounting": {RoleType.FINANCE}, "Tax": {RoleType.FINANCE}, "Payroll": {RoleType.FINANCE, RoleType.PEOPLE},
    "Auditing": {RoleType.FINANCE}, "Budgeting": {RoleType.FINANCE, RoleType.OPERATIONS},
    "Forecasting": {RoleType.FINANCE, RoleType.SALES, RoleType.DATA, RoleType.OPERATIONS},
    "Compliance": {RoleType.LEGAL, RoleType.OPERATIONS, RoleType.FINANCE},
    "Fraud": {RoleType.OPERATIONS, RoleType.DATA, RoleType.LEGAL},
    "Risk management": {RoleType.OPERATIONS, RoleType.FINANCE, RoleType.LEGAL},
    "Security": {RoleType.ENGINEERING}, "Networking": {RoleType.ENGINEERING},
    "Renewals": {RoleType.CUSTOMER_SUCCESS, RoleType.SALES},
    "Logistics": {RoleType.OPERATIONS}, "Supply chain": {RoleType.OPERATIONS},
    "Statistics": {RoleType.DATA, RoleType.RESEARCH}, "Social media": {RoleType.MARKETING},
    "Customer support": {RoleType.CUSTOMER_SUCCESS}, "Intercom": {RoleType.CUSTOMER_SUCCESS},
    "Databricks": {RoleType.DATA, RoleType.ENGINEERING}, "MongoDB": {RoleType.DATA, RoleType.ENGINEERING},
    "Excel": {RoleType.FINANCE, RoleType.OPERATIONS, RoleType.DATA, RoleType.SALES, RoleType.MARKETING},
    "Machine learning": {RoleType.ENGINEERING, RoleType.DATA, RoleType.RESEARCH, RoleType.PRODUCT},
    "Computer vision": {RoleType.ENGINEERING, RoleType.DATA, RoleType.RESEARCH},
    "Process improvement": {RoleType.OPERATIONS, RoleType.CUSTOMER_SUCCESS, RoleType.FINANCE},
}  # fmt: skip


def skills_of(title: str, description: str, role: RoleType, limit: int = 12) -> list[str]:
    text = f"{title}\n{description}"
    hits: list[tuple[int, str]] = []
    for skill, pattern in _SKILL_RE:
        if skill in ROLE_ONLY and role not in ROLE_ONLY[skill]:
            continue
        match = pattern.search(text)
        if match:
            hits.append((match.start(), skill))
    if not any(skill == "Golang" for _, skill in hits):
        match = _GO.search(text)
        if match:
            hits.append((match.start(), "Go"))
    hits.sort()
    return [skill for _, skill in hits[:limit]]


_MONEY = re.compile(
    r"(?P<cur>US\$|USD\s?|\$|£|€|EUR\s?|GBP\s?|CAD\s?\$?|C\$|A\$|AUD\s?\$?|₹|INR\s?|SGD\s?\$?|S\$)\s?"
    r"(?P<lo>\d{2,3}(?:[,.]\d{3})+|\d{2,3}\s?[kK])"
    r"\s?(?:-|–|—|to)\s?"
    r"(?:US\$|USD\s?|\$|£|€|EUR\s?|GBP\s?|CAD\s?\$?|C\$|A\$|AUD\s?\$?|₹|INR\s?|SGD\s?\$?|S\$)?\s?"
    r"(?P<hi>\d{2,3}(?:[,.]\d{3})+|\d{2,3}\s?[kK])"
)
_CURRENCY = {"$": "USD", "US$": "USD", "USD": "USD", "£": "GBP", "GBP": "GBP", "€": "EUR",
             "EUR": "EUR", "CAD": "CAD", "CAD$": "CAD", "C$": "CAD", "A$": "AUD", "AUD": "AUD",
             "AUD$": "AUD", "₹": "INR", "INR": "INR", "SGD": "SGD", "SGD$": "SGD", "S$": "SGD"}  # fmt: skip


def _amount(text: str) -> int:
    text = text.strip().lower()
    if text.endswith("k"):
        return int(float(text[:-1].strip()) * 1000)
    return int(re.sub(r"[,.]", "", text))


def salary_from_text(description: str) -> tuple[int, int, str] | None:
    for match in _MONEY.finditer(description):
        currency = _CURRENCY.get(match.group("cur").replace(" ", ""))
        low, high = _amount(match.group("lo")), _amount(match.group("hi"))
        window = description[match.end() : match.end() + 40].lower()
        if "hour" in window or "/hr" in window or "month" in window:
            continue
        if currency and 15_000 <= low <= high <= 5_000_000 and high <= low * 4:
            return low, high, currency
    return None


_HEADINGS = re.compile(
    r"^(about the role|the role|role overview|about this role|what you('|’)?ll do|what you will do|"
    r"the opportunity|your mission|your role|position summary|job summary|overview|role summary|"
    r"about the job|the job|what you('|’)ll be doing|responsibilities|in this role|the impact you('|’)ll have|"
    r"about the position|your impact|the position|position overview|job description|about the team|the team)\s*:?\s*$",
    re.I,
)
_BOILERPLATE = re.compile(
    r"equal opportunity|accommodation|we are an|founded in|our mission is|is on a mission|"
    r"background check|privacy|benefits include|e-verify|recruitment fraud|about (us|the company)",
    re.I,
)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"])", text) if s.strip()]


def summary_of(description: str, company: str, limit: int = 420) -> str | None:
    """Two or three sentences about the role, not about the company."""
    lines = [line.strip() for line in description.splitlines() if line.strip()]
    start = next((i + 1 for i, line in enumerate(lines) if _HEADINGS.match(line)), 0)
    intro = re.compile(
        rf"^(at {re.escape(company)}|{re.escape(company)}\b|about {re.escape(company)}|we are|we're|who we are|our company)",
        re.I,
    )
    picked: list[str] = []
    for line in lines[start:] + (lines[:start] if start else []):
        line = line.removeprefix("- ").strip()
        if len(line) < 60 or _BOILERPLATE.search(line) or _HEADINGS.match(line):
            continue
        if not picked and (intro.match(line) or not line[0].isupper()):
            continue
        for sentence in _sentences(line):
            if len(sentence) < 30:
                continue
            if sum(len(s) for s in picked) + len(sentence) > limit:
                return " ".join(picked) if picked else sentence[:limit].rsplit(" ", 1)[0] + "…"
            picked.append(sentence)
            if len(picked) == 3:
                return " ".join(picked)
    return " ".join(picked) or None


# --- fetching -----------------------------------------------------------------


_BLOCKS = [
    "p",
    "div",
    "li",
    "ul",
    "ol",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "tr",
    "section",
    "table",
]


def to_text(markup: str | None) -> str:
    """Plain text, one line per block element. Inline tags do not break a sentence."""
    if not markup:
        return ""
    # Greenhouse returns HTML-escaped HTML, so unescape before parsing.
    soup = BeautifulSoup(html.unescape(markup), "html.parser")
    for tag in soup.find_all("br"):
        tag.replace_with("\n")
    for tag in soup.find_all("li"):
        tag.insert(0, "- ")
    for tag in soup.find_all(_BLOCKS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    lines = [re.sub(r"\s+", " ", line).strip() for line in soup.get_text("").splitlines()]
    return "\n".join(line for line in lines if line and line != "-")


def _ts(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, int | float):  # Lever: epoch milliseconds
        return datetime.fromtimestamp(value / 1000, tz=UTC)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _split_locations(value: str | None) -> list[str]:
    if not value:
        return []
    parts = re.split(r"\s*(?:;|\|| or | • )\s*", value)
    return [p.strip() for p in parts if p.strip()][:8]


def fetch_json(
    client: httpx.Client, url: str, params: dict[str, str], cache: Path | None, key: str
) -> Any:
    if cache is not None:
        path = cache / f"{key}.json"
        if path.exists():
            return json.loads(path.read_text())
    response = client.get(url, params=params)
    response.raise_for_status()
    data = response.json()
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
        (cache / f"{key}.json").write_text(json.dumps(data))
    return data


def raw_postings(
    client: httpx.Client, source: str, token: str, cache: Path | None
) -> list[dict[str, Any]]:
    """One dict per posting with the same keys, whatever the source."""
    key = f"{source}-{token}"
    out: list[dict[str, Any]] = []
    if source == "greenhouse":
        data = fetch_json(
            client, f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs",
            {"content": "true", "pay_transparency": "true"}, cache, key,
        )  # fmt: skip
        for j in data.get("jobs", []):
            pay = None
            for item in j.get("pay_input_ranges") or []:
                if item.get("min_cents") and item.get("max_cents") and item.get("currency_type"):
                    pay = (
                        item["min_cents"] // 100,
                        item["max_cents"] // 100,
                        item["currency_type"],
                    )
                    break
            out.append({
                "id": str(j["id"]), "title": j["title"].strip(), "url": j.get("absolute_url"),
                "locations": _split_locations((j.get("location") or {}).get("name")),
                "department": ", ".join(d["name"] for d in j.get("departments", []) if d.get("name")) or None,
                "description": to_text(j.get("content")), "workplace": None, "employment": None,
                "pay": pay, "posted_at": _ts(j.get("first_published") or j.get("updated_at")),
            })  # fmt: skip
    elif source == "lever":
        data = fetch_json(
            client, f"https://api.lever.co/v0/postings/{token}", {"mode": "json"}, cache, key
        )
        for j in data:
            cats = j.get("categories") or {}
            parts = [j.get("descriptionPlain") or to_text(j.get("description"))]
            for block in j.get("lists", []):
                parts.append(block.get("text", ""))
                parts.append(to_text(block.get("content")))
            parts.append(j.get("additionalPlain") or "")
            pay = None
            rng = j.get("salaryRange") or {}
            if (
                rng.get("min")
                and rng.get("max")
                and rng.get("currency")
                and "year" in str(rng.get("interval", "")).lower()
            ):
                pay = (int(rng["min"]), int(rng["max"]), rng["currency"])
            locations = cats.get("allLocations") or _split_locations(cats.get("location"))
            out.append({
                "id": str(j["id"]), "title": j["text"].strip(), "url": j.get("hostedUrl"),
                "locations": [str(x) for x in locations][:8],
                "department": cats.get("team") or cats.get("department"),
                "description": "\n".join(p.strip() for p in parts if p and p.strip()),
                "workplace": j.get("workplaceType"), "employment": cats.get("commitment"),
                "pay": pay, "posted_at": _ts(j.get("createdAt")),
            })  # fmt: skip
    elif source == "ashby":
        data = fetch_json(
            client, f"https://api.ashbyhq.com/posting-api/job-board/{token}",
            {"includeCompensation": "true"}, cache, key,
        )  # fmt: skip
        for j in data.get("jobs", []):
            if j.get("isListed") is False:
                continue
            pay = None
            for comp in ((j.get("compensation") or {}).get("summaryComponents")) or []:
                if (
                    comp.get("compensationType") == "Salary" and comp.get("minValue")
                    and comp.get("maxValue") and comp.get("currencyCode")
                    and "YEAR" in str(comp.get("interval", "")).upper()
                ):  # fmt: skip
                    pay = (int(comp["minValue"]), int(comp["maxValue"]), comp["currencyCode"])
                    break
            locations = [j.get("location")] + [
                s.get("location") for s in j.get("secondaryLocations") or []
            ]
            workplace = (
                "remote"
                if j.get("isRemote") and not j.get("workplaceType")
                else j.get("workplaceType")
            )
            out.append({
                "id": str(j["id"]), "title": j["title"].strip(), "url": j.get("jobUrl"),
                "locations": [str(x) for x in locations if x][:8],
                "department": j.get("department") or j.get("team"),
                "description": to_text(j.get("descriptionHtml")) or (j.get("descriptionPlain") or ""),
                "workplace": workplace, "employment": j.get("employmentType"),
                "pay": pay, "posted_at": _ts(j.get("publishedAt")),
            })  # fmt: skip
    return out


def to_job(board: tuple[str, str, str, str, str, str], raw: dict[str, Any]) -> JobData | None:
    source, token, name, domain, industry, size = board
    description = raw["description"]
    title = raw["title"]
    if not (600 <= len(description) <= 14_000) or len(title) > 120:
        return None
    locations = raw["locations"]
    role = role_type_of(title, raw["department"])
    pay = raw["pay"] or salary_from_text(description)
    if pay and not (re.fullmatch(r"[A-Z]{3}", pay[2]) and 15_000 <= pay[0] <= pay[1]):
        pay = None
    return JobData(
        company=CompanyData(
            name=name, domain=domain, industry=Industry(industry), size=CompanySize(size)
        ),
        source=JobSourceKind(source),
        board_token=token,
        external_id=raw["id"],
        url=raw["url"],
        title=title,
        description=description,
        locations=locations,
        country_codes=[c for c in countries_of(locations) if c not in _REGIONS][:6],
        work_mode=work_mode_of(raw["workplace"], locations, title, description),
        seniority=seniority_of(title),
        employment_type=employment_type_of(title, raw["employment"]),
        role_type=role,
        salary_min=pay[0] if pay else None,
        salary_max=pay[1] if pay else None,
        salary_currency=pay[2] if pay else None,
        industry=Industry(industry),
        skills=skills_of(title, description, role),
        summary=summary_of(description, name),
        posted_at=raw["posted_at"],
    )


# --- choosing a spread --------------------------------------------------------


def _stable(job: JobData) -> str:
    return hashlib.sha256(f"{job.source}:{job.board_token}:{job.external_id}".encode()).hexdigest()


def choose(jobs: list[JobData], count: int) -> list[JobData]:
    """Greedy pick: each step takes the posting that adds the most variety."""
    by_role: dict[RoleType, list[JobData]] = defaultdict(list)
    for job in sorted(jobs, key=_stable):
        if job.role_type in QUOTAS and job.summary and len(job.skills) >= 2:
            by_role[job.role_type].append(job)

    chosen: list[JobData] = []
    seen_titles: set[tuple[str, str]] = set()
    companies: Counter[str] = Counter()
    countries: Counter[str] = Counter()
    for role, share in QUOTAS.items():
        quota = round(count * share)
        pool = by_role[role]
        levels: Counter[str] = Counter()
        modes: Counter[str] = Counter()
        role_companies: Counter[str] = Counter()
        for _ in range(quota):
            best: JobData | None = None
            best_cost = 0.0
            for job in pool:
                if (job.company.name, job.title.lower()) in seen_titles:
                    continue
                country = job.country_codes[0] if job.country_codes else "??"
                cost = (
                    3.0 * role_companies[job.company.name]
                    + 0.6 * companies[job.company.name]
                    + 1.0 * countries[country]
                    + 2.0 * levels[str(job.seniority)]
                    + 1.5 * modes[str(job.work_mode)]
                    + (2.0 if not job.country_codes else 0.0)
                    + (0.0 if job.salary_min else 0.7)
                )
                if best is None or cost < best_cost:
                    best, best_cost = job, cost
            if best is None:
                break
            chosen.append(best)
            seen_titles.add((best.company.name, best.title.lower()))
            companies[best.company.name] += 1
            role_companies[best.company.name] += 1
            countries[best.country_codes[0] if best.country_codes else "??"] += 1
            levels[str(best.seniority)] += 1
            modes[str(best.work_mode)] += 1
    return sorted(
        chosen, key=lambda j: (j.company.name.lower(), j.title.lower(), j.external_id or "")
    )


def report(jobs: list[JobData]) -> None:
    def show(label: str, values: list[str]) -> None:
        print(f"  {label}: " + ", ".join(f"{k} {v}" for k, v in Counter(values).most_common(14)))

    print(f"{len(jobs)} postings from {len({j.company.name for j in jobs})} companies")
    show("role_type", [str(j.role_type) for j in jobs])
    show("seniority", [str(j.seniority) for j in jobs])
    show("work_mode", [str(j.work_mode) for j in jobs])
    show("country", [j.country_codes[0] if j.country_codes else "??" for j in jobs])
    show("source", [str(j.source) for j in jobs])
    show("industry", [str(j.industry) for j in jobs])
    print(f"  with salary: {sum(1 for j in jobs if j.salary_min)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=None, help="keep raw API responses here")
    parser.add_argument("--count", type=int, default=300)
    args = parser.parse_args()

    jobs: list[JobData] = []
    with httpx.Client(
        timeout=40, headers={"User-Agent": USER_AGENT}, follow_redirects=True
    ) as client:
        for board in BOARDS:
            source, token = board[0], board[1]
            try:
                raws = raw_postings(client, source, token, args.cache)
            except Exception as exc:  # one broken board must not stop the rest
                print(f"  {source}:{token} FAILED {exc!r}", file=sys.stderr)
                continue
            kept = [job for raw in raws if (job := to_job(board, raw)) is not None]
            jobs.extend(kept)
            print(f"  {source}:{token:<32} {len(raws):>5} fetched, {len(kept):>5} usable")
            time.sleep(0.2)

    print(f"total usable: {len(jobs)}")
    chosen = choose(jobs, args.count)
    report(chosen)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps([job.model_dump(mode="json") for job in chosen], indent=1, ensure_ascii=False)
        + "\n"
    )
    print(f"wrote {OUT} ({OUT.stat().st_size / 1_000_000:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
