"""Every route commits its session before the response is sent.

A yield dependency in FastAPI's default "request" scope ends after the
response: the web app saved a preference, reloaded the list at once and got
the old rows. ``scope="function"`` commits first.
"""

from __future__ import annotations

from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from app.core.db import get_session


def _session_scopes(dependant: Dependant) -> list[str | None]:
    found = [dependant.scope] if dependant.call is get_session else []
    for sub in dependant.dependencies:
        found += _session_scopes(sub)
    return found


def test_every_route_commits_before_responding() -> None:
    from app.main import app

    def routes(items: list[object]) -> list[APIRoute]:
        found: list[APIRoute] = []
        for item in items:
            if isinstance(item, APIRoute):
                found.append(item)
            elif hasattr(item, "original_router"):  # an included router
                found += routes(list(item.original_router.routes))
        return found

    checked = 0
    for route in routes(list(app.routes)):
        if True:
            for scope in _session_scopes(route.dependant):
                checked += 1
                assert scope == "function", f"{route.path}: get_session scope {scope!r}"
    assert checked > 20
