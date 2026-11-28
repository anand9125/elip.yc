"""HTTP routes for the `companies` module. Mounted at `/api/companies` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/companies", tags=["companies"])

# P3-S3: introductions (company side). The candidate side is mounted by app.main.
from app.companies.intros.api import company_router as _intros_router  # noqa: E402

router.include_router(_intros_router)

# P3-S1: organizations, members, invitations and access.
from app.companies.orgs.api import router as orgs_router  # noqa: E402

router.include_router(orgs_router)
