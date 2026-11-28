"""HTTP routes for the `companies` module. Mounted at `/api/companies` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

from app.companies.roles.api import router as roles_router  # P3-S2

router = APIRouter(prefix="/companies", tags=["companies"])

router.include_router(roles_router)  # P3-S2
