"""L4: every email the product sends uses the shared layout, reads the same in
its text part, and links only to pages that exist in the web app (or to API
routes that exist).

The web routes are read from ``web/src/app`` (each ``page.tsx``), so a link to
a page that was renamed or never built fails here.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import pytest

from app.companies.applications import emails as app_emails
from app.companies.hires import emails as hire_emails
from app.companies.intros import emails as intro_emails
from app.companies.orgs.service import org_email
from app.core.auth_codes import code_email
from app.core.auth_config import get_auth_settings
from app.core.email import EmailMessage
from app.delivery.digest.render import DigestItem, render
from app.main import app as api_app

WEB_APP = Path(__file__).resolve().parents[3] / "web" / "src" / "app"
_ID = uuid.UUID("01936f3e-0000-7000-8000-000000000001")
_LATER = datetime.now(UTC) + timedelta(days=10)


def _web_routes() -> list[re.Pattern[str]]:
    """Each page.tsx under web/src/app as a path pattern; (groups) vanish, [x] matches a segment."""
    out = []
    for page in WEB_APP.rglob("page.tsx"):
        parts = [p for p in page.parent.relative_to(WEB_APP).parts if not p.startswith("(")]
        rx = ""
        for p in parts:
            if p.startswith("[[..."):
                rx += r"(?:/[^/]+)*"
            elif p.startswith("["):
                rx += r"/[^/]+"
            else:
                rx += "/" + re.escape(p)
        out.append(re.compile(f"^{rx or '/'}/?$"))
    return out


def _api_routes() -> list[re.Pattern[str]]:
    out = []
    for route in api_app.routes:
        path = getattr(route, "path", None)
        if path and path.startswith("/api/"):
            out.append(re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$"))
    return out


def _links(message: EmailMessage) -> set[str]:
    found = set(re.findall(r'href="([^"]+)"', message.html or ""))
    found |= set(re.findall(r"https?://\S+", message.text))
    return {u.replace("&amp;", "&").rstrip(".,)") for u in found}


def _all_emails() -> dict[str, EmailMessage]:
    mail = app_emails.Mail(application_id=str(_ID), company="Northwind", role_title="Data Engineer")
    accepted = intro_emails.AcceptedEmails(
        intro_id=_ID,
        company="Northwind",
        role_title="Data Engineer",
        introduced_at=datetime(2026, 11, 20, tzinfo=UTC),
        person_email="asha@example.com",
        person_name="Asha Rao",
        person_contact_email="asha@example.com",
        person_phone="+91 00000 00000",
        member_emails=["nora@northwind.example"],
        member_name="Nora",
    )
    match: Any = SimpleNamespace(
        id=_ID,
        label=None,
        headline_reason='Payments work [profile: "x"]',
        to_check=["Pay?"],
        gaps=[],
    )
    job: Any = SimpleNamespace(
        title="Staff Engineer",
        company=SimpleNamespace(name="TallyHQ"),
        locations=["Remote"],
        work_mode=None,
    )
    return {
        "sign_in_code": code_email("asha@example.com", "123456"),
        "digest": render(
            digest_id=_ID,
            profile_id=_ID,
            to="asha@example.com",
            name="Asha Rao",
            day=date(2026, 11, 29),
            items=[DigestItem(match=match, job=job)],
        ),
        "org_approved": org_email(
            "o@n.example",
            "Northwind is approved",
            ["Approved."],
            "organization.approved",
            ("Start hiring", f"{get_auth_settings().web_origin}/company"),
        ),  # fmt: skip
        "org_invitation": org_email(
            "m@n.example",
            "Join Northwind",
            ["You are invited."],
            "org.invitation",
            ("Join Northwind", f"{get_auth_settings().web_origin}/company/join?token=abc"),
        ),  # fmt: skip
        "intro_request": intro_emails.request_email(
            intro_emails.RequestEmail(
                intro_id=_ID,
                to="asha@example.com",
                person_name="Asha Rao",
                company="Northwind",
                role_title="Data Engineer",
                reasons=['Built pipelines [profile: "x"]'],
                appeal="Remote",
                note="We liked your work.",
                member_name="Nora",
                expires_at=_LATER,
            )
        ),
        "intro_accepted_person": intro_emails.accepted_to_person(accepted),
        "intro_accepted_company": intro_emails.accepted_to_company(
            accepted, "nora@northwind.example"
        ),
        "application_sent": app_emails.sent_to_person(mail, "asha@example.com", "Asha Rao"),
        "application_received": app_emails.received_to_member(mail, "nora@n.example", str(_ID)),
        "application_opened": app_emails.opened_to_person(mail, "asha@example.com", "Asha"),
        "application_status": app_emails.status_to_person(
            mail, "asha@example.com", "Asha", "interview"
        ),
        "refund_decided": hire_emails.refund_decided(
            to="o@n.example",
            request_id=_ID,
            role_title="Data Engineer",
            fee="EUR 8,000",
            approved=False,
            reason="Outside the window.",
        ),  # fmt: skip
        "claim_decided": hire_emails.claim_decided(
            to="o@n.example", claim_id=_ID, role_title="Data Engineer", accepted=True, reason=None
        ),
    }


EMAILS = _all_emails()


@pytest.mark.parametrize("kind", sorted(EMAILS))
def test_email_uses_the_layout(kind: str) -> None:
    m = EMAILS[kind]
    assert m.html, f"{kind} has no HTML part"
    assert 'class="card"' in m.html and 'class="brand"' in m.html
    assert '<meta name="color-scheme" content="light dark">' in m.html
    assert "prefers-color-scheme: dark" in m.html
    assert 'name="viewport"' in m.html
    # The text part says what the HTML says: the title is in both.
    title = re.search(r"<h1>(.*?)</h1>", m.html)
    assert title and title.group(1).replace("&#x27;", "'").replace("&amp;", "&") in m.text
    assert m.subject and m.tags.get("kind")


@pytest.mark.parametrize("kind", sorted(EMAILS))
def test_email_links_resolve(kind: str) -> None:
    web, api = _web_routes(), _api_routes()
    origin = get_auth_settings().web_origin.rstrip("/")
    links = _links(EMAILS[kind])
    assert links, f"{kind} has no link"
    for url in links:
        assert url.startswith(origin), f"{kind}: {url} is not on the web app"
        path = urlsplit(url).path or "/"
        ok = any(r.match(path) for r in (api if path.startswith("/api/") else web))
        assert ok, f"{kind}: {url} goes to no page"


def test_route_reader_sees_the_app() -> None:
    routes = _web_routes()
    assert any(r.match("/company/roles/abc") for r in routes)
    assert not any(r.match("/companies/roles/abc/applications/x") for r in routes)
