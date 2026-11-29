"""The API: app factory, health check and one router per module."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute
from pydantic import BaseModel

from app import models as _all_models  # noqa: F401  (every table's mapper, so FKs resolve)
from app.admin.api import router as admin_router
from app.agent.api import router as agent_router
from app.companies.api import router as companies_router
from app.companies.applications.api import candidate_router as applications_router  # P3-S4
from app.companies.hires.api import admin_router as hires_admin_router
from app.companies.intros.api import candidate_router as introductions_router  # P3-S3
from app.core import fake_replies
from app.core.account import router as account_router
from app.core.auth import CurrentUser, get_current_user
from app.core.auth_api import router as auth_router
from app.core.config import get_settings
from app.core.db import check_database, dispose_engine
from app.core.errors import ErrorResponse, install_error_handlers
from app.core.logging import RequestContextMiddleware, configure_logging
from app.core.security_headers import SecurityHeadersMiddleware
from app.delivery.api import router as delivery_router
from app.evals.api import router as evals_router
from app.jobs.api import router as jobs_router
from app.jobs.public_api import router as public_jobs_router  # P3-S4
from app.matching.api import router as matching_router
from app.people.api import router as people_router

API_PREFIX = "/api"
VERSION = "0.1.0"

MODULE_ROUTERS = (
    auth_router,
    account_router,
    people_router,
    jobs_router,
    matching_router,
    agent_router,
    delivery_router,
    companies_router,
    hires_admin_router,  # P3-S5: /api/admin/hires
    introductions_router,  # P3-S3: /api/introductions (candidate side)
    applications_router,  # P3-S4: /api/applications (candidate side)
    public_jobs_router,  # P3-S4: /api/public/jobs (no sign-in)
    admin_router,  # P3-S8: /api/admin/spend and /api/admin/ingestion (read-only)
    evals_router,
)


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "down"]
    name: str
    version: str
    environment: str


def _operation_id(route: APIRoute) -> str:
    """Short, stable operation ids, so the generated web client reads well."""
    tag = str(route.tags[0]) if route.tags else "app"
    return f"{tag}_{route.name}"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    fake_replies.install()
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)

    app = FastAPI(
        title=settings.public_name,
        version=VERSION,
        lifespan=lifespan,
        generate_unique_id_function=_operation_id,
        responses={
            401: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
        },
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(SecurityHeadersMiddleware)  # L3
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)

    @app.get(
        "/health",
        response_model=HealthResponse,
        tags=["system"],
        responses={503: {"model": HealthResponse}},
    )
    async def health(response: Response) -> HealthResponse:
        """Liveness plus a database check. 503 when the database does not answer."""
        database_ok = await check_database()
        if not database_ok:
            response.status_code = 503
        return HealthResponse(
            status="ok" if database_ok else "degraded",
            database="ok" if database_ok else "down",
            name=settings.public_name,
            version=VERSION,
            environment=settings.app_env,
        )

    @app.get(f"{API_PREFIX}/me", response_model=CurrentUser, tags=["system"])
    async def me(user: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
        """The signed-in user."""
        return user

    for router in MODULE_ROUTERS:
        app.include_router(router, prefix=API_PREFIX)

    return app


app = create_app()
