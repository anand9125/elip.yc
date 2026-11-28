"""HTTP routes for the `companies` module. Mounted at `/api/companies` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

from app.companies.roles.api import router as roles_router  # P3-S2

router = APIRouter(prefix="/companies", tags=["companies"])

router.include_router(roles_router)  # P3-S2

# P3-S1: organizations, members, invitations and access.
from app.companies.orgs.api import router as orgs_router  # noqa: E402

router.include_router(orgs_router)
