"""HTTP routes for the `companies` module. Mounted at `/api/companies` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

from app.companies.roles.api import router as roles_router  # P3-S2

router = APIRouter(prefix="/companies", tags=["companies"])

# P3-S3: introductions (company side). The candidate side is mounted by app.main.
from app.companies.intros.api import company_router as _intros_router  # noqa: E402

router.include_router(_intros_router)
router.include_router(roles_router)  # P3-S2

# P3-S1: organizations, members, invitations and access.
from app.companies.orgs.api import router as orgs_router  # noqa: E402

router.include_router(orgs_router)

# P3-S5: hires and fees (company side here; the admin router is mounted by app.main).
from app.companies.hires.api import admin_router as hires_admin_router  # noqa: E402, F401
from app.companies.hires.api import router as hires_router  # noqa: E402

router.include_router(hires_router)

# P3-S4: applications (company side). The candidate side is mounted by app.main.
from app.companies.applications.api import company_router as _applications_router  # noqa: E402

router.include_router(_applications_router)
