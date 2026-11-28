"""HTTP routes for the `companies` module. Mounted at `/api/companies` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/companies", tags=["companies"])
