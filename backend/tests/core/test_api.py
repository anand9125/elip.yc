"""The app: health, the one error shape, request ids and the development auth override."""

from __future__ import annotations

import uuid

import httpx
import pytest
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import db as core_db
from app.core.auth_models import User
from app.core.config import get_settings
from app.core.errors import ConflictError
from app.main import create_app


async def test_health_is_ok(client: httpx.AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["environment"] == "test"
    assert body["name"] == get_settings().public_name
    assert response.headers["X-Request-ID"]


async def test_health_is_503_when_the_database_is_down(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down() -> bool:
        return False

    monkeypatch.setattr("app.main.check_database", down)
    response = await client.get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] == "down"


async def test_request_id_is_echoed(client: httpx.AsyncClient) -> None:
    response = await client.get("/health", headers={"X-Request-ID": "abc-123"})
    assert response.headers["X-Request-ID"] == "abc-123"


async def test_openapi_document_is_served(client: httpx.AsyncClient) -> None:
    response = await client.get("/openapi.json")
    assert response.status_code == 200
    spec = response.json()
    assert spec["paths"]["/health"]["get"]["operationId"] == "system_health"
    assert "/api/me" in spec["paths"]


async def test_unknown_route_uses_the_error_shape(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/nope", headers={"X-Request-ID": "rid-1"})
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Not Found", "details": {}, "request_id": "rid-1"}
    }


class _Body(BaseModel):
    count: int


@pytest.fixture
async def probe_client(db: AsyncSession) -> httpx.AsyncClient:
    """An app with a few routes that fail in each way a route can fail."""
    app = create_app()
    router = APIRouter(prefix="/probe", tags=["probe"])

    @router.get("/conflict")
    async def conflict() -> None:
        raise ConflictError("Already applied.", details={"job_id": "j1"})

    @router.get("/stub")
    async def stub() -> None:
        raise NotImplementedError("jobs.service.search is built in P1-S2")

    @router.get("/crash")
    async def crash() -> None:
        raise RuntimeError("secret internal detail")

    @router.post("/validate")
    async def validate(body: _Body) -> _Body:
        return body

    app.include_router(router, prefix="/api")
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def test_app_error_shape(probe_client: httpx.AsyncClient) -> None:
    response = await probe_client.get("/api/probe/conflict")
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "conflict"
    assert error["message"] == "Already applied."
    assert error["details"] == {"job_id": "j1"}
    assert error["request_id"] == response.headers["X-Request-ID"]


async def test_stub_service_maps_to_501(probe_client: httpx.AsyncClient) -> None:
    response = await probe_client.get("/api/probe/stub")
    assert response.status_code == 501
    assert response.json()["error"]["code"] == "not_implemented"
    assert "P1-S2" in response.json()["error"]["message"]


async def test_unhandled_error_hides_the_detail(probe_client: httpx.AsyncClient) -> None:
    response = await probe_client.get("/api/probe/crash")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret" not in response.text


async def test_validation_error_shape(probe_client: httpx.AsyncClient) -> None:
    response = await probe_client.post("/api/probe/validate", json={"count": "many"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_failed"
    assert error["details"]["fields"][0]["field"] == "body.count"


async def test_protected_route_needs_a_user(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_dev_header_acts_as_a_user_and_creates_it(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    response = await client.get("/api/me", headers={"X-Dev-User": "Asha@Example.test"})
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == "asha@example.test"
    assert body["role"] == "candidate"

    # The same email is the same user, and the id works as well as the email.
    again = await client.get("/api/me", headers={"X-Dev-User": body["id"]})
    assert again.json()["id"] == body["id"]
    assert await db.scalar(select(func.count()).select_from(User)) == 1


async def test_dev_header_role(client: httpx.AsyncClient) -> None:
    response = await client.get(
        "/api/me", headers={"X-Dev-User": "hr@acme.test", "X-Dev-Role": "company_member"}
    )
    assert response.json()["role"] == "company_member"
    bad = await client.get("/api/me", headers={"X-Dev-User": "x@acme.test", "X-Dev-Role": "king"})
    assert bad.status_code == 400


async def test_dev_header_unknown_id_or_garbage(client: httpx.AsyncClient) -> None:
    unknown = await client.get("/api/me", headers={"X-Dev-User": str(uuid.uuid4())})
    assert unknown.status_code == 401
    garbage = await client.get("/api/me", headers={"X-Dev-User": "not-an-email"})
    assert garbage.status_code == 400


async def test_dev_header_is_ignored_in_production(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "app_env", "production")
    response = await client.get("/api/me", headers={"X-Dev-User": "asha@example.test"})
    assert response.status_code == 401


async def test_request_session_commits_on_success_and_rolls_back_on_error(db: AsyncSession) -> None:
    async with core_db.session_scope() as session:
        session.add(User(email="kept@example.test"))
    with pytest.raises(RuntimeError):
        async with core_db.session_scope() as session:
            session.add(User(email="lost@example.test"))
            await session.flush()
            raise RuntimeError("boom")
    emails = (await db.scalars(select(User.email))).all()
    assert emails == ["kept@example.test"]


async def test_updated_at_moves_on_update(db: AsyncSession) -> None:
    user = User(email="t@example.test")
    db.add(user)
    await db.commit()
    await db.refresh(user)
    assert user.id.version == 7
    first = user.updated_at
    user.name = "T"
    await db.commit()
    await db.refresh(user)
    assert user.updated_at > first
    assert user.created_at <= first


def test_operation_ids_are_unique() -> None:
    """The generated web client keys operations by id; a duplicate silently types one
    route with another's parameters (P3-S8: the company agent's routes)."""
    import warnings
    from collections import Counter

    from app.main import create_app

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        doc = create_app().openapi()
    ids = Counter(op["operationId"] for path in doc["paths"].values() for op in path.values())
    assert [k for k, n in ids.items() if n > 1] == []
