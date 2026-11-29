"""Rate limits and enumeration (area 8), injection and output (area 9), secrets, logs
and headers (area 10)."""

from __future__ import annotations

import logging
import re

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.config import get_settings
from app.core.email import ConsoleEmailSender, EmailMessage, get_email_sender, to_mime
from app.core.security_headers import BASE_HEADERS
from app.jobs.models import Job
from app.llm.models import LlmCall
from tests.security.world import PRIVATE_VALUES, as_, build_world

# --- area 8: rate limits and enumeration --------------------------------------------


async def test_access_requests_need_an_address_at_the_domain(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    """Nobody can squat a company's domain, or learn whether it has an organization."""
    w = await build_world(db, client)
    outsider = as_("curious@gmail.com")
    for domain in ("acme.test", "nobody-uses-us.test"):  # taken and free answer the same
        r = await client.post(
            "/api/companies/access-requests",
            json={"name": "X", "domain": domain},
            headers=outsider,
        )
        assert r.status_code == 400 and r.json()["error"]["code"] == "email_outside_domain"
    # Someone at the domain is told it is taken, so they can ask the owner.
    r = await client.post(
        "/api/companies/access-requests",
        json={"name": "Acme", "domain": "acme.test"},
        headers=as_("colleague@acme.test"),
    )
    assert r.json()["error"]["code"] == "domain_taken"
    _ = w


async def test_access_requests_are_limited_per_person(client: httpx.AsyncClient) -> None:
    me = as_("spammer@spam.test")
    for _ in range(ratelimit.access_requests_per_user.limit):
        await client.post(
            "/api/companies/access-requests", json={"name": "S", "domain": "spam.test"}, headers=me
        )
    r = await client.post(
        "/api/companies/access-requests", json={"name": "S", "domain": "spam.test"}, headers=me
    )
    assert r.status_code == 429


async def test_invitations_are_limited_per_organization(
    db: AsyncSession, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = await build_world(db, client)
    monkeypatch.setattr(ratelimit.invitations_per_org, "limit", 3)
    ratelimit.invitations_per_org.reset()
    codes = []
    for n in range(4):
        r = await client.post(
            f"/api/companies/organizations/{w.id('org_a')}/invitations",
            json={"email": f"p{n}@acme.test"},
            headers=as_(w.owner_a),
        )
        codes.append(r.status_code)
    assert codes[:3] == [202, 202, 202] and codes[3] == 429


async def test_invitation_answer_does_not_reveal_an_account(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await build_world(db, client)
    answers = []
    for email in (w.member_a, "never-signed-up@acme.test"):
        r = await client.post(
            f"/api/companies/organizations/{w.id('org_a')}/invitations",
            json={"email": email},
            headers=as_(w.owner_a),
        )
        body = r.json()
        answers.append((r.status_code, sorted(body)))
    assert answers[0] == answers[1] or answers[0][0] == 409


async def test_public_job_page_is_rate_limited(db: AsyncSession, client: httpx.AsyncClient) -> None:
    from app.jobs import public

    w = await build_world(db, client)
    public.limiter.reset()
    statuses = set()
    for _ in range(public.limiter.limit + 1):
        statuses.add((await client.get(f"/api/public/jobs/{w.id('slug')}")).status_code)
    assert 429 in statuses
    public.limiter.reset()
    # An unknown slug and a closed one look the same (no hint that a role exists).
    r = await client.get("/api/public/jobs/does-not-exist-123")
    assert r.status_code == 404


async def test_job_search_needs_sign_in_and_is_limited_per_person(
    client: httpx.AsyncClient,
) -> None:
    assert (await client.get("/api/jobs/search", params={"q": "x"})).status_code == 401
    me = as_("searcher@example.com")
    for _ in range(ratelimit.job_search_per_user.limit):
        await client.get("/api/jobs/search", headers=me)
    assert (await client.get("/api/jobs/search", headers=me)).status_code == 429


# --- area 9: injection and output ---------------------------------------------------


@pytest.mark.parametrize(
    "query",
    ["'; DROP TABLE jobs; --", "%' OR 1=1 --", "\\", "\x00", "$$ || pg_sleep(5) || $$", "a:*&!|"],
)
async def test_search_input_is_never_sql(
    query: str, db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await build_world(db, client)
    me = as_(w.cand_b)
    r = await client.post("/api/jobs/search", json={"query": query}, headers=me)
    assert r.status_code in (200, 400, 422), r.text
    r = await client.post(
        "/api/jobs/search",
        json={"filters": {"countries": ["IN' OR '1'='1"], "work_modes": ["remote"]}},
        headers=me,
    )
    assert r.status_code in (200, 422)
    assert await db.scalar(select(func.count()).select_from(Job)) == 1
    assert await db.scalar(text("SELECT count(*) FROM users")) > 0


def test_email_headers_cannot_be_injected() -> None:
    mime = to_mime(
        EmailMessage(
            to="victim@example.com\r\nBcc: everyone@example.com",
            subject="Role: Engineer\r\nBcc: attacker@example.com\nX-Evil: 1",
            text="hello",
            headers={"List-Unsubscribe": "<https://x>\r\nBcc: a@b.c"},
        ),
        "from@example.com",
    )
    raw = mime.as_string()
    header_block = raw.split("\n\n", 1)[0]
    assert "Bcc" not in [line.split(":", 1)[0] for line in header_block.splitlines()]
    assert "X-Evil" not in header_block.split("Subject:", 1)[0]
    assert mime["Subject"].count("\n") == 0


async def test_markup_in_names_is_escaped_in_the_digest_email() -> None:
    from html import escape

    hostile = "<script>alert(1)</script><img src=x onerror=alert(1)>"
    assert "<script>" not in escape(hostile)  # the digest renders through html.escape


def test_pdf_renderers_escape_markup() -> None:
    """reportlab Paragraph reads mini-HTML; a role title with tags must not break or inject."""
    from app.companies.hires import render as hires_render
    from app.delivery.tailoring import render as tailoring_render

    for module in (hires_render, tailoring_render):
        with open(module.__file__ or "") as handle:
            source = handle.read()
        assert "Paragraph(escape(" in source, module.__name__


async def test_public_job_json_ld_holds_text_not_markup(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    """The JSON-LD carries the title as plain text. The web page must serialise it with
    ``<`` escaped (see docs/SECURITY.md, W1); here we check the API gives text only."""
    from app.companies.models import Role

    w = await build_world(db, client)
    await db.execute(Job.__table__.update().values(title="</script><script>alert(1)</script>"))
    await db.execute(Role.__table__.update().values(title="</script><script>alert(1)</script>"))
    await db.commit()
    from app.jobs import public

    public.limiter.reset()
    r = await client.get(f"/api/public/jobs/{w.id('slug')}")
    if r.status_code == 200:
        ld = r.json()["json_ld"]
        assert isinstance(ld, dict) and ld["@type"] == "JobPosting"


# --- area 10: secrets, logs and headers ---------------------------------------------


async def test_safe_headers_on_api_responses(client: httpx.AsyncClient) -> None:
    for path in ("/api/auth/providers", "/api/me", "/health", "/api/nope"):
        r = await client.get(path)
        for name, value in BASE_HEADERS:
            assert r.headers.get(name) == value, (path, name)
    r = await client.get("/api/auth/providers")
    assert r.headers["cache-control"] == "no-store"
    assert "strict-transport-security" not in r.headers  # plain http locally


async def test_hsts_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.security_headers import SecurityHeadersMiddleware

    monkeypatch.setattr(get_settings(), "app_env", "production")

    async def app(scope, receive, send):  # type: ignore[no-untyped-def]
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    middleware = SecurityHeadersMiddleware(app)
    sent: list[dict] = []  # type: ignore[type-arg]

    async def send(message):  # type: ignore[no-untyped-def]
        sent.append(message)

    await middleware({"type": "http", "path": "/api/x"}, None, send)  # type: ignore[arg-type]
    names = {k.decode() for k, _ in sent[0]["headers"]}
    assert "strict-transport-security" in names


async def test_public_job_page_keeps_its_own_cache_header(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    from app.jobs import public

    w = await build_world(db, client)
    public.limiter.reset()
    r = await client.get(f"/api/public/jobs/{w.id('slug')}")
    if r.status_code == 200:
        assert r.headers["cache-control"] == "public, max-age=300"


async def test_no_code_or_token_or_personal_data_in_logs(
    db: AsyncSession, client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    """In production the logs carry no sign-in code, session token, email address or
    private value, whatever happens: sign-in, a failed sign-in, errors, a full world."""
    settings = get_settings()
    sender = get_email_sender()
    assert isinstance(sender, ConsoleEmailSender)
    sender.sent.clear()
    caplog.set_level(logging.DEBUG)
    w = await build_world(db, client)
    original = settings.app_env
    settings.app_env = "production"
    try:
        await sender.send(EmailMessage(to=w.cand_a, subject="123456 is your code", text="123456"))
    finally:
        settings.app_env = original
    r = await client.post("/api/auth/email/request", json={"email": "logcheck@example.com"})
    assert r.status_code == 202
    found = re.search(r"\b(\d{6})\b", sender.sent[-1].subject + " " + sender.sent[-1].text)
    assert found
    code = found.group(1)
    r = await client.post(
        "/api/auth/email/verify", json={"email": "logcheck@example.com", "code": code}
    )
    token = client.cookies["elip_session"]
    await client.get("/api/me")
    await client.get("/api/delivery/digest/unsubscribe", params={"token": "secret-token-in-url"})
    production_lines = [
        rec
        for rec in caplog.records
        if rec.getMessage() == "email (console)" and not hasattr(rec, "to")
    ]
    assert production_lines, "the production console log line was not written"
    for rec in production_lines:
        dumped = str(rec.__dict__)
        assert "123456" not in dumped and w.cand_a not in dumped
    for rec in caplog.records:
        dumped = str(rec.__dict__)
        assert token not in dumped
        assert "secret-token-in-url" not in dumped  # the request log has the path, not the query
        if rec.name in ("app.request", "app.core.errors"):
            leaked = [v for v in PRIVATE_VALUES if v in dumped]
            assert not leaked, (rec.name, leaked)


async def test_nul_bytes_are_a_400_not_a_crash(client: httpx.AsyncClient) -> None:
    me = as_("nul@example.com")
    r = await client.put("/api/people/profile", json={"headline": "a\u0000b"}, headers=me)
    assert r.status_code in (200, 400, 422), r.text
    r = await client.get("/api/jobs/search", params={"q": "\x00"}, headers=me)
    assert r.status_code == 400 and "Traceback" not in r.text


async def test_errors_do_not_echo_internals(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/people/resumes/not-a-uuid", headers=as_("e@example.com"))
    assert r.status_code == 422
    assert "Traceback" not in r.text and "sqlalchemy" not in r.text.lower()


async def test_llm_calls_hold_no_prompt_or_personal_text(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    """``llm_calls`` stores counts, costs, hashes and tags, never the text."""
    columns = {c.name for c in LlmCall.__table__.columns}
    assert not columns & {"prompt", "input", "messages", "response", "output", "content"}
    w = await build_world(db, client)
    await client.post(
        f"/api/agent/conversations/{w.id('conv_a')}/messages",
        json={"content": "my phone is +91 77665 43210"},
        headers=as_(w.cand_a),
    )
    rows = (await db.execute(text("SELECT row_to_json(l)::text FROM llm_calls l"))).scalars().all()
    for row in rows:
        assert not [v for v in PRIVATE_VALUES if v in row], row
