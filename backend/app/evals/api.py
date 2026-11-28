"""HTTP routes for the `evals` module. Mounted at `/api/evals` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/evals", tags=["evals"])
