"""HTTP routes for the `jobs` module. Mounted at `/api/jobs` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/jobs", tags=["jobs"])
