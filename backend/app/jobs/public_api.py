"""``GET /api/public/jobs/{slug}``: the public page of a hosted job (P3-S4).

No sign-in. Rate limited per client address. The response holds no personal
data, so it may be cached by browsers and shared caches for a few minutes.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import AppError, ErrorResponse, error_response
from app.jobs import public

router = APIRouter(prefix="/public/jobs", tags=["public"])

DbSession = Annotated[AsyncSession, Depends(get_session, scope="function")]

SAFE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.get(
    "/{slug}",
    response_model=public.PublicJob,
    responses={410: {"model": ErrorResponse}, 429: {"model": ErrorResponse}},
)
async def get_public_job(
    slug: str, request: Request, response: Response, session: DbSession
) -> public.PublicJob | JSONResponse:
    """An open hosted job. 404 for an unknown slug or a job that is not hosted
    (scraped jobs have no page here); 410 ``job_closed`` when its role is paused
    or closed; 429 ``rate_limited``."""
    response.headers.update(SAFE_HEADERS)
    try:
        public.limiter.check(_client(request))
        page = await public.get_public_job(session, slug[:200])
    except AppError as exc:  # errors carry the same safe headers
        failed = error_response(exc.status_code, exc.code, exc.message, exc.details)
        failed.headers.update(SAFE_HEADERS)
        failed.headers["Cache-Control"] = (
            "no-store" if exc.status_code == 429 else "public, max-age=60"
        )
        return failed
    response.headers["Cache-Control"] = "public, max-age=300"
    return page
