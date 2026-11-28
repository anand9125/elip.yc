"""HTTP routes for the `matching` module. Mounted at `/api/matching` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/matching", tags=["matching"])
