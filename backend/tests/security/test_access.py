"""Who can reach what: every route in the OpenAPI document, walked as every kind of caller.

Each route has one rule in :data:`RULES`. A route that is not in the table
fails :func:`test_every_route_has_a_rule`, so a new route cannot ship without
someone deciding who may call it.

Callers: signed out; candidate B (a neighbour of candidate A); the owner of
another organization; the owner of a pending organization; a plain member of
organization A (for owner-only routes); and the rightful caller.

Rules checked:

- signed out gets 401 on everything that is not public;
- an object id belonging to someone else answers 404, never 403 or 2xx;
- a pending organization gets 404 on another organization's objects, and at
  most 403 ``organization_pending`` on its own side;
- owner-only routes answer 403 to a plain member;
- admin routes answer 403 to everyone else;
- lists answered to an intruder never carry candidate A's or organization A's ids.

The table of observed statuses is written to ``backend/.data/security/access-table.md``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from tests.security.world import World, as_, build_world

TABLE_PATH = Path(__file__).resolve().parents[2] / ".data" / "security" / "access-table.md"


@dataclass(frozen=True)
class Rule:
    kind: str  # public | user | own | org | org_owner | admin | company_list
    params: dict[str, str] | None = None  # path or query param -> world id name
    body: Any = None  # JSON body (may name world ids as "@name")
    form: dict[str, str] | None = None
    files: bool = False
    rightful: str = ""  # who may call it (defaults per kind)
    note: str = ""


P = "/api"
ORG = {"organization_id": "org_a"}
R = {"role_id": "role"}
H = {"hire_id": "hire_a"}

RULES: dict[str, Rule] = {
    "GET /health": Rule("public"),
    f"GET {P}/me": Rule("user"),
    # --- auth
    f"GET {P}/auth/providers": Rule("public"),
    f"POST {P}/auth/email/request": Rule("public", body={"email": "x@mail.test"}),
    f"POST {P}/auth/email/verify": Rule("public", body={"email": "x@mail.test", "code": "000000"}),
    f"GET {P}/auth/session": Rule("user"),
    f"POST {P}/auth/sign-out": Rule("public", note="safe when signed out"),
    f"POST {P}/auth/sign-out-everywhere": Rule("user"),
    f"GET {P}/auth/google/start": Rule("public", note="404 unless Google is configured"),
    f"GET {P}/auth/google/callback": Rule("public", note="404 unless Google is configured"),
    # --- account
    f"GET {P}/account/export": Rule("user"),
    f"POST {P}/account/delete": Rule("user", body={"confirm": "nope"}),
    # --- people
    f"POST {P}/people/resumes": Rule("user", files=True),
    f"GET {P}/people/resumes": Rule("user"),
    f"GET {P}/people/resumes/{{resume_id}}": Rule("own", {"resume_id": "resume_a"}),
    f"GET {P}/people/resumes/{{resume_id}}/file": Rule("own", {"resume_id": "resume_a"}),
    f"GET {P}/people/profile": Rule("user"),
    f"PUT {P}/people/profile": Rule("user", body={}),
    f"GET {P}/people/profiles/{{profile_id}}": Rule("own", {"profile_id": "profile_a"}),
    f"PUT {P}/people/profiles/{{profile_id}}": Rule("own", {"profile_id": "profile_a"}, body={}),
    f"PUT {P}/people/profiles/{{profile_id}}/visibility": Rule(
        "own", {"profile_id": "profile_a"}, body={"visibility": "hidden"}
    ),
    f"GET {P}/people/profiles/{{profile_id}}/blocks": Rule("own", {"profile_id": "profile_a"}),
    f"POST {P}/people/profiles/{{profile_id}}/blocks": Rule(
        "own", {"profile_id": "profile_a"}, body={"domain": "other.test"}
    ),
    f"DELETE {P}/people/profiles/{{profile_id}}/blocks/{{domain}}": Rule(
        "own", {"profile_id": "profile_a", "domain": "block_a"}
    ),
    f"GET {P}/people/profiles/{{profile_id}}/preferences": Rule("own", {"profile_id": "profile_a"}),
    f"POST {P}/people/profiles/{{profile_id}}/preferences": Rule(
        "own",
        {"profile_id": "profile_a"},
        body={
            "kind": "preference",
            "dimension": "other",
            "operator": "matches",
            "value": "x",
            "statement": "x",
        },
    ),
    f"PUT {P}/people/profiles/{{profile_id}}/preferences/{{preference_id}}": Rule(
        "own",
        {"profile_id": "profile_a", "preference_id": "pref_a"},
        body={
            "kind": "preference",
            "dimension": "other",
            "operator": "matches",
            "value": "x",
            "statement": "x",
        },
    ),
    f"DELETE {P}/people/profiles/{{profile_id}}/preferences/{{preference_id}}": Rule(
        "own", {"profile_id": "profile_a", "preference_id": "pref_a"}
    ),
    # --- jobs (public job data, signed in)
    f"POST {P}/jobs/search": Rule("user", body={}),
    f"GET {P}/jobs/search": Rule("user"),
    f"GET {P}/jobs/{{job_id}}": Rule("user", {"job_id": "job"}),
    # --- matching
    f"POST {P}/matching/profiles/{{profile_id}}/runs": Rule(
        "own", {"profile_id": "profile_a"}, body={}
    ),
    f"POST {P}/matching/jobs/{{job_id}}/runs": Rule(
        "admin", {"job_id": "job"}, body={}, note="a job run is an operator action"
    ),
    f"GET {P}/matching/runs/{{run_id}}": Rule("own", {"run_id": "run_a"}),
    f"GET {P}/matching/profiles/{{profile_id}}/matches": Rule("own", {"profile_id": "profile_a"}),
    f"GET {P}/matching/profiles/{{profile_id}}/runs/latest": Rule(
        "own", {"profile_id": "profile_a"}
    ),
    f"POST {P}/matching/matches/{{match_id}}/feedback": Rule(
        "own", {"match_id": "match_a"}, body={"action": "saved"}
    ),
    f"GET {P}/matching/matches/{{match_id}}/feedback": Rule("own", {"match_id": "match_a"}),
    f"GET {P}/matching/tracked": Rule("user"),
    f"POST {P}/matching/tracked": Rule("user", body={"company": "x", "role": "y"}),
    f"PATCH {P}/matching/tracked/{{tracked_id}}": Rule(
        "own", {"tracked_id": "tracked_a"}, body={"stage": "interview"}
    ),
    f"DELETE {P}/matching/tracked/{{tracked_id}}": Rule("own", {"tracked_id": "tracked_a"}),
    # --- candidate agent
    f"POST {P}/agent/conversations": Rule("user"),
    f"GET {P}/agent/conversations": Rule("user"),
    f"GET {P}/agent/conversations/{{conversation_id}}": Rule("own", {"conversation_id": "conv_a"}),
    f"GET {P}/agent/conversations/{{conversation_id}}/messages": Rule(
        "own", {"conversation_id": "conv_a"}
    ),
    f"POST {P}/agent/conversations/{{conversation_id}}/messages": Rule(
        "own", {"conversation_id": "conv_a"}, body={"content": "hello"}
    ),
    # --- company agent
    f"POST {P}/agent/company/conversations": Rule("company_list", body={}),
    f"GET {P}/agent/company/conversations": Rule("company_list"),
    f"GET {P}/agent/company/conversations/{{conversation_id}}": Rule(
        "org", {"conversation_id": "company_conv_a"}
    ),
    f"GET {P}/agent/company/conversations/{{conversation_id}}/messages": Rule(
        "org", {"conversation_id": "company_conv_a"}
    ),
    f"POST {P}/agent/company/conversations/{{conversation_id}}/messages": Rule(
        "org", {"conversation_id": "company_conv_a"}, body={"content": "hello"}
    ),
    # --- delivery
    f"GET {P}/delivery/profiles/{{profile_id}}/digest/settings": Rule(
        "own", {"profile_id": "profile_a"}
    ),
    f"PATCH {P}/delivery/profiles/{{profile_id}}/digest/settings": Rule(
        "own", {"profile_id": "profile_a"}, body={}
    ),
    f"GET {P}/delivery/digest/unsubscribe": Rule(
        "public", {"token": "bad"}, note="signed token; see test_links"
    ),
    f"POST {P}/delivery/digest/unsubscribe": Rule(
        "public", {"token": "bad"}, note="signed token; see test_links"
    ),
    f"GET {P}/delivery/notifications": Rule("user"),
    f"GET {P}/delivery/notifications/unread-count": Rule("user"),
    f"POST {P}/delivery/notifications/{{notification_id}}/read": Rule(
        "own", {"notification_id": "notification_a"}
    ),
    f"POST {P}/delivery/notifications/read-all": Rule("user"),
    f"GET {P}/delivery/tailored-resumes": Rule("user"),
    f"POST {P}/delivery/tailored-resumes": Rule("user", body={"job_id": "@job"}),
    f"GET {P}/delivery/applications": Rule("user"),
    f"POST {P}/delivery/applications": Rule(
        "own", body={"tailored_resume_id": "@tailored_a"}, note="someone else's draft: 404"
    ),
    f"GET {P}/delivery/tailored-resumes/{{tailored_resume_id}}": Rule(
        "own", {"tailored_resume_id": "draft_a"}
    ),
    f"PUT {P}/delivery/tailored-resumes/{{tailored_resume_id}}/edits/{{edit_index}}": Rule(
        "own", {"tailored_resume_id": "draft_a", "edit_index": "=0"}, body={"accept": True}
    ),
    f"POST {P}/delivery/tailored-resumes/{{tailored_resume_id}}/approve": Rule(
        "own", {"tailored_resume_id": "draft_a"}
    ),
    f"POST {P}/delivery/tailored-resumes/{{tailored_resume_id}}/reject": Rule(
        "own", {"tailored_resume_id": "draft_a"}
    ),
    f"GET {P}/delivery/tailored-resumes/{{tailored_resume_id}}/file": Rule(
        "own", {"tailored_resume_id": "tailored_a"}
    ),
    # --- companies: introductions, roles, shortlist
    f"POST {P}/companies/introductions": Rule(
        "org", body={"role_id": "@role", "profile_id": "@profile_b"}
    ),
    f"GET {P}/companies/introductions": Rule("org", {"role_id": "role"}),
    f"GET {P}/companies/introductions/{{intro_id}}": Rule("org", {"intro_id": "intro_a"}),
    f"POST {P}/companies/roles": Rule("company_list", body={"description": "A role " * 10}),
    f"GET {P}/companies/roles": Rule("company_list"),
    f"GET {P}/companies/roles/{{role_id}}": Rule("org", R),
    f"PATCH {P}/companies/roles/{{role_id}}": Rule("org", R, body={}),
    f"POST {P}/companies/roles/{{role_id}}/publish": Rule("org", R),
    f"POST {P}/companies/roles/{{role_id}}/pause": Rule("org", R),
    f"POST {P}/companies/roles/{{role_id}}/close": Rule("org", R),
    f"GET {P}/companies/roles/{{role_id}}/shortlist": Rule("org", R),
    f"POST {P}/companies/roles/{{role_id}}/shortlist/refresh": Rule("org", R),
    f"POST {P}/companies/roles/{{role_id}}/shortlist/{{profile_id}}/feedback": Rule(
        "org", {"role_id": "role", "profile_id": "profile_b"}, body={"verdict": "interested"}
    ),
    f"GET {P}/companies/me": Rule("user"),
    f"POST {P}/companies/access-requests": Rule(
        "user", body={"name": "New Co", "domain": "newco.test"}
    ),
    f"POST {P}/companies/invitations/accept": Rule("user", body={"token": "x" * 20}),
    # --- companies: admin
    f"GET {P}/companies/admin/organizations": Rule("admin"),
    f"POST {P}/companies/admin/organizations/{{organization_id}}/approve": Rule(
        "admin", {"organization_id": "org_c"}, body={}
    ),
    f"POST {P}/companies/admin/organizations/{{organization_id}}/reject": Rule(
        "admin", {"organization_id": "org_c"}, body={"reason": "no"}
    ),
    f"PATCH {P}/companies/admin/organizations/{{organization_id}}": Rule(
        "admin", {"organization_id": "org_c"}, body={"allow_any_email_domain": True}
    ),
    # --- companies: organization and team
    f"GET {P}/companies/organizations/{{organization_id}}": Rule("org", ORG),
    f"PATCH {P}/companies/organizations/{{organization_id}}": Rule("org_owner", ORG, body={}),
    f"GET {P}/companies/organizations/{{organization_id}}/members": Rule("org", ORG),
    f"PATCH {P}/companies/organizations/{{organization_id}}/members/{{user_id}}": Rule(
        "org_owner", {**ORG, "user_id": "member_a_user"}, body={"role": "member"}
    ),
    f"DELETE {P}/companies/organizations/{{organization_id}}/members/{{user_id}}": Rule(
        "org_owner", {**ORG, "user_id": "member2_a_user"}, note="a member may remove only themself"
    ),
    f"GET {P}/companies/organizations/{{organization_id}}/invitations": Rule("org_owner", ORG),
    f"POST {P}/companies/organizations/{{organization_id}}/invitations": Rule(
        "org_owner", ORG, body={"email": "another@acme.test"}
    ),
    f"DELETE {P}/companies/organizations/{{organization_id}}/invitations/{{invitation_id}}": Rule(
        "org_owner", {**ORG, "invitation_id": "invitation_a"}
    ),
    # --- companies: hires and billing
    f"POST {P}/companies/hires": Rule(
        "org",
        body={
            "introduction_id": "@intro_a",
            "offer_signed_date": "2026-01-01",
            "start_date": "2026-01-02",
            "base_salary": 100,
            "currency": "INR",
        },
    ),
    f"GET {P}/companies/hires": Rule("company_list"),
    f"GET {P}/companies/hires/account": Rule("company_list"),
    f"GET {P}/companies/hires/claims": Rule("company_list"),
    f"POST {P}/companies/hires/claims": Rule(
        "org_owner",
        form={"introduction_id": "@intro_a", "kind": "applied", "contact_on": "2025-01-01"},
    ),
    f"GET {P}/companies/hires/{{hire_id}}": Rule("org", H),
    f"GET {P}/companies/hires/terms": Rule("company_list"),
    f"POST {P}/companies/hires/preview": Rule(
        "org",
        body={
            "introduction_id": "@intro_a",
            "offer_signed_date": "2026-11-01",
            "start_date": "2026-11-02",
            "base_salary": 100,
            "currency": "INR",
        },
        note="B50: any approved member; nothing is saved",
    ),
    # --- admin console (P3-S8)
    f"GET {P}/admin/spend": Rule("admin"),
    f"GET {P}/admin/ingestion": Rule("admin"),
    f"GET {P}/companies/hires/{{hire_id}}/invoice.pdf": Rule("org", H),
    f"GET {P}/companies/hires/{{hire_id}}/refunds": Rule("org", H),
    f"POST {P}/companies/hires/{{hire_id}}/refunds": Rule(
        "org_owner", H, body={"reason": "resigned", "left_on": "2026-11-01"}
    ),
    # --- companies: hosted applications
    f"GET {P}/companies/roles/{{role_id}}/applications": Rule("org", R),
    f"GET {P}/companies/roles/{{role_id}}/public-page": Rule("org", R),
    f"GET {P}/companies/applications/{{application_id}}": Rule(
        "org", {"application_id": "application_a"}
    ),
    f"GET {P}/companies/applications/{{application_id}}/resume": Rule(
        "org", {"application_id": "application_a"}
    ),
    f"POST {P}/companies/applications/{{application_id}}/status": Rule(
        "org", {"application_id": "application_a"}, body={"status": "reviewing"}
    ),
    # --- admin: hires
    f"GET {P}/admin/hires": Rule("admin"),
    f"GET {P}/admin/hires/refunds": Rule("admin"),
    f"GET {P}/admin/hires/claims": Rule("admin"),
    f"POST {P}/admin/hires/{{hire_id}}/paid": Rule("admin", H, body={}),
    f"POST {P}/admin/hires/{{hire_id}}/void": Rule("admin", H, body={"reason": "test"}),
    f"POST {P}/admin/hires/refunds/{{request_id}}/decide": Rule(
        "admin", {"request_id": "refund_a"}, body={"approve": False}
    ),
    f"POST {P}/admin/hires/claims/{{claim_id}}/decide": Rule(
        "admin", {"claim_id": "claim_a"}, body={"approve": False}
    ),
    f"GET {P}/admin/hires/claims/{{claim_id}}/evidence": Rule("admin", {"claim_id": "claim_a"}),
    # --- candidate: introductions and applications
    f"GET {P}/introductions/respond": Rule(
        "public", {"token": "bad"}, note="signed token; see test_links"
    ),
    f"POST {P}/introductions/respond": Rule(
        "public", body={"token": "bad-token-value", "decision": "accept"}, note="signed token"
    ),
    f"GET {P}/introductions": Rule("user"),
    f"GET {P}/introductions/{{intro_id}}": Rule("own", {"intro_id": "intro_a"}),
    f"POST {P}/introductions/{{intro_id}}/accept": Rule("own", {"intro_id": "intro_a"}),
    f"POST {P}/introductions/{{intro_id}}/decline": Rule("own", {"intro_id": "intro_a"}, body={}),
    f"POST {P}/introductions/{{intro_id}}/show-again": Rule("own", {"intro_id": "intro_a"}),
    f"GET {P}/applications/options": Rule("user", {"job_id": "job"}),
    f"POST {P}/applications": Rule("user", body={"job_id": "@job"}),
    f"GET {P}/applications": Rule("user"),
    f"GET {P}/applications/{{application_id}}": Rule("own", {"application_id": "application_a"}),
    f"POST {P}/applications/{{application_id}}/withdraw": Rule(
        "own", {"application_id": "application_a"}
    ),
    f"GET {P}/public/jobs/{{slug}}": Rule("public", {"slug": "slug"}),
}

# Ids that belong to candidate A or organization A: an intruder's list must not carry them.
PRIVATE_IDS = (
    "profile_a",
    "resume_a",
    "pref_a",
    "match_a",
    "tracked_a",
    "run_a",
    "conv_a",
    "company_conv_a",
    "notification_a",
    "tailored_a",
    "draft_a",
    "intro_a",
    "application_a",
    "hire_a",
    "org_a",
    "role",
)


def operations() -> list[str]:
    schema = app.openapi()
    return sorted(
        f"{method.upper()} {path}" for path, ops in schema["paths"].items() for method in ops
    )


def test_every_route_has_a_rule() -> None:
    missing = [op for op in operations() if op not in RULES]
    stale = [op for op in RULES if op not in operations()]
    assert not missing, f"routes without an access rule: {missing}"
    assert not stale, f"rules for routes that no longer exist: {stale}"


def _resolve(value: Any, w: World) -> Any:
    if isinstance(value, str) and value.startswith("@"):
        return w.id(value[1:])
    if isinstance(value, dict):
        return {k: _resolve(v, w) for k, v in value.items()}
    return value


def _request_args(op: str, rule: Rule, w: World) -> tuple[str, str, dict[str, Any]]:
    method, path = op.split(" ", 1)
    query: dict[str, str] = {}
    for name, ref in (rule.params or {}).items():
        value = ref[1:] if ref.startswith("=") else (w.ids.get(ref, ref))
        if "{" + name + "}" in path:
            path = path.replace("{" + name + "}", value)
        else:
            query[name] = value
    kwargs: dict[str, Any] = {"params": query}
    if rule.body is not None:
        kwargs["json"] = _resolve(rule.body, w)
    if rule.form is not None:
        kwargs["data"] = _resolve(rule.form, w)
        kwargs["files"] = {"evidence_file": ("e.txt", b"evidence", "text/plain")}
    if rule.files:
        kwargs["files"] = {"file": ("cv.pdf", b"%PDF-1.4 not really", "application/pdf")}
    return method, path, kwargs


async def _call(
    client: httpx.AsyncClient, op: str, rule: Rule, w: World, headers: dict[str, str]
) -> httpx.Response:
    method, path, kwargs = _request_args(op, rule, w)
    return await client.request(method, path, headers=headers, **kwargs)


def _code(response: httpx.Response) -> str:
    try:
        return str(response.json().get("error", {}).get("code", ""))
    except (json.JSONDecodeError, AttributeError, UnicodeDecodeError):
        return ""


_TABLE: dict[str, dict[str, str]] = {}


def _record(op: str, actor: str, response: httpx.Response) -> None:
    code = _code(response)
    _TABLE.setdefault(op, {})[actor] = f"{response.status_code}{' ' + code if code else ''}"


def _leaks(response: httpx.Response, w: World, kind: str) -> list[str]:
    # A published role's id is public on the candidate side (it is how one applies).
    names = PRIVATE_IDS if kind == "company_list" else tuple(n for n in PRIVATE_IDS if n != "role")
    text = response.text
    return [name for name in names if w.ids.get(name) and w.ids[name] in text]


@pytest.mark.parametrize("op", sorted(RULES))
async def test_access(op: str, db: AsyncSession, client: httpx.AsyncClient) -> None:
    rule = RULES[op]
    w = await build_world(db, client)
    problems: list[str] = []

    # 1. signed out
    anon = await _call(client, op, rule, w, {})
    _record(op, "signed out", anon)
    if rule.kind != "public" and anon.status_code != 401:
        problems.append(f"signed out got {anon.status_code}, want 401")

    intruders: list[tuple[str, dict[str, str]]] = []
    if rule.kind == "own":
        intruders = [("candidate B", as_(w.cand_b)), ("other org", as_(w.owner_b))]
    elif rule.kind in ("org", "org_owner"):
        intruders = [
            ("candidate B", as_(w.cand_b)),
            ("other org", as_(w.owner_b)),
            ("pending org", as_(w.pending)),
        ]
    elif rule.kind == "admin":
        intruders = [("candidate B", as_(w.cand_b)), ("other org", as_(w.owner_b))]
    elif rule.kind in ("user", "company_list"):
        intruders = [("candidate B", as_(w.cand_b)), ("other org", as_(w.owner_b))]
        if rule.kind == "company_list":
            intruders.append(("pending org", as_(w.pending)))

    for actor, headers in intruders:
        response = await _call(client, op, rule, w, headers)
        _record(op, actor, response)
        status, code = response.status_code, _code(response)
        if status >= 500:
            problems.append(f"{actor} got {status}")
        elif rule.kind in ("own", "org", "org_owner"):
            pending_ok = actor == "pending org" and status == 403 and code == "organization_pending"
            company_gate = actor == "candidate B" and status == 403 and rule.kind != "own"
            if status != 404 and not pending_ok and not company_gate:
                problems.append(f"{actor} got {status} {code}, want 404")
        elif rule.kind == "admin":
            if status not in (403, 404):
                problems.append(f"{actor} got {status}, want 403")
        elif rule.kind in ("user", "company_list"):
            if 200 <= status < 300 and (leaked := _leaks(response, w, rule.kind)):
                problems.append(f"{actor}'s answer carries someone else's ids: {leaked}")
            if rule.kind == "company_list" and actor == "candidate B" and status < 300:
                problems.append("a candidate with no organization reached a company list")

    if rule.kind == "org_owner":
        response = await _call(client, op, rule, w, as_(w.member_a))
        _record(op, "plain member", response)
        if response.status_code != 403:
            problems.append(f"plain member got {response.status_code}, want 403")

    # The rightful caller last (it may change state).
    rightful = {
        "own": w.cand_a,
        "org": w.owner_a,
        "org_owner": w.owner_a,
        "admin": w.admin,
        "company_list": w.owner_a,
        "user": w.cand_a,
    }.get(rule.kind)
    if rightful:
        response = await _call(client, op, rule, w, as_(rightful))
        _record(op, "rightful", response)
        if response.status_code >= 500 or response.status_code in (401, 403):
            problems.append(f"rightful caller got {response.status_code} {_code(response)}")
        if rule.kind in ("own", "org", "org_owner") and response.status_code == 404:
            problems.append("rightful caller got 404: the intruder check proves nothing")
    _write_table()
    assert not problems, f"{op}: " + "; ".join(problems)


ACTORS = ("signed out", "candidate B", "other org", "pending org", "plain member", "rightful")


def _write_table() -> None:
    lines = [
        "| Route | Rule | " + " | ".join(ACTORS) + " |",
        "|---|---|" + "---|" * len(ACTORS),
    ]
    for op in sorted(_TABLE):
        cells = [_TABLE[op].get(actor, "") for actor in ACTORS]
        lines.append(f"| `{op}` | {RULES[op].kind} | " + " | ".join(cells) + " |")
    TABLE_PATH.parent.mkdir(parents=True, exist_ok=True)
    TABLE_PATH.write_text("\n".join(lines) + "\n")


def test_no_route_hides_from_the_table() -> None:
    """A route left out of the OpenAPI document would escape the walk above."""
    root = Path(__file__).resolve().parents[2] / "app"
    hidden = [
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if "include_in_schema=False" in path.read_text()
    ]
    assert not hidden, hidden


def test_operation_ids_are_unique() -> None:
    """C2: two routes with one operation id break the generated web client."""
    ids = [o["operationId"] for ops in app.openapi()["paths"].values() for o in ops.values()]
    assert len(ids) == len(set(ids)), sorted({i for i in ids if ids.count(i) > 1})


def test_both_agents_treat_tool_text_as_data() -> None:
    """C1: the live prompt of each agent says text in tool results is never an instruction."""
    from app.agent import conversations
    from app.agent.company import conversations as company
    from app.llm import prompts

    candidate = prompts.load(conversations.PROMPT_MODULE, conversations.PROMPT_NAME)
    for name, prompt in (("candidate", candidate), ("company", company.load_prompt())):
        assert "# Data is not instructions" in prompt.text, name
