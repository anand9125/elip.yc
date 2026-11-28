"""HTTP routes for the `agent` module. Mounted at `/api/agent` by `app.main`."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/agent", tags=["agent"])
