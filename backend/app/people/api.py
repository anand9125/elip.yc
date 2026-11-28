"""HTTP routes for the `people` module. Mounted at `/api/people` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/people", tags=["people"])
