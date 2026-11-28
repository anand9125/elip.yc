"""Safe default headers on every response (L3).

The API answers JSON, a few files and two small HTML pages. None of them is
meant to be framed, sniffed, cached by a shared cache, or to run script:

- ``X-Content-Type-Options: nosniff``: a file is only ever what its type says;
- ``X-Frame-Options: DENY`` and CSP ``frame-ancestors 'none'``: no clickjacking;
- ``Content-Security-Policy``: no script, no plugins, forms only to this origin;
  inline styles are allowed for the small HTML pages;
- ``Referrer-Policy: no-referrer``: signed links in a URL never leak onwards;
- ``Cross-Origin-Opener-Policy`` and ``Cross-Origin-Resource-Policy``: same-origin;
- ``Cache-Control: no-store`` on ``/api`` unless the route set its own (the
  public job page sets a public cache);
- ``Strict-Transport-Security`` in production only (development is plain http).

A route that sets one of these itself keeps its own value.
"""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings

CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)

BASE_HEADERS: tuple[tuple[str, str], ...] = (
    ("x-content-type-options", "nosniff"),
    ("x-frame-options", "DENY"),
    ("referrer-policy", "no-referrer"),
    ("content-security-policy", CSP),
    ("cross-origin-opener-policy", "same-origin"),
    ("cross-origin-resource-policy", "same-origin"),
    ("permissions-policy", "camera=(), microphone=(), geolocation=(), payment=()"),
)
HSTS = ("strict-transport-security", "max-age=31536000; includeSubDomains")


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.hsts = get_settings().is_production

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_api = str(scope.get("path", "")).startswith("/api")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                extra = list(BASE_HEADERS)
                if self.hsts:
                    extra.append(HSTS)
                if is_api:
                    extra.append(("cache-control", "no-store"))
                for name, value in extra:
                    if name.encode() not in present:
                        headers.append((name.encode(), value.encode()))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)
